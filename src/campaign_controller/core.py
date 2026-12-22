from __future__ import annotations

import concurrent.futures
import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from .machine import collect_machine_profile


STATE_VERSION = 1
STOP_FILENAME = "STOP_REQUESTED"
LOCK_FILENAME = ".controller.lock"
_ATOMIC_REPLACE_ATTEMPTS = 5
_ATOMIC_REPLACE_RETRY_SECONDS = 0.01


class ControllerError(RuntimeError):
    pass


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _atomic_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2, sort_keys=True)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())

    try:
        for attempt in range(_ATOMIC_REPLACE_ATTEMPTS):
            try:
                os.replace(tmp, path)
                return
            except PermissionError as exc:
                is_windows_access_denied = getattr(exc, "winerror", None) == 5
                if not is_windows_access_denied or attempt + 1 == _ATOMIC_REPLACE_ATTEMPTS:
                    raise
                time.sleep(_ATOMIC_REPLACE_RETRY_SECONDS)
    except OSError:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _read_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _safe_campaign_id(value: str) -> str:
    value = value.strip()
    if not value or value in {".", ".."}:
        raise ControllerError("campaign_id vide ou invalide")
    if any(sep and sep in value for sep in (os.sep, os.altsep)):
        raise ControllerError("campaign_id ne doit pas contenir de séparateur de chemin")
    return value


@dataclass(frozen=True)
class CampaignConfig:
    source_path: Path
    campaign_id: str
    root_dir: Path
    command: tuple[str, ...]
    working_directory: Path
    environment: dict[str, str]
    seed_start: int = 1_000_000
    fixed_workers: int | None = None
    calibration_enabled: bool = True
    calibration_candidates: tuple[int, ...] | None = None
    calibration_rounds: int = 1
    calibration_max_workers: int | None = None
    run_timeout_seconds: float | None = None
    min_free_disk_gb: float = 5.0
    max_consecutive_failures: int = 20

    @classmethod
    def from_file(cls, path: str | os.PathLike[str], campaign_id: str | None = None) -> "CampaignConfig":
        source = Path(path).expanduser().resolve()
        raw = _read_json(source)
        base = source.parent

        configured_id = campaign_id or str(raw.get("campaign_id", "")).strip()
        configured_id = _safe_campaign_id(configured_id)

        root_raw = Path(str(raw.get("root_dir", "../runtime/campaigns"))).expanduser()
        root_dir = root_raw if root_raw.is_absolute() else (base / root_raw).resolve()

        work_raw = Path(str(raw.get("working_directory", "."))).expanduser()
        workdir = work_raw if work_raw.is_absolute() else (base / work_raw).resolve()

        command = raw.get("command")
        if not isinstance(command, list) or not command or not all(isinstance(item, str) and item for item in command):
            raise ControllerError("command doit être une liste JSON non vide de chaînes")
        if not workdir.exists() or not workdir.is_dir():
            raise ControllerError(f"working_directory introuvable: {workdir}")

        calibration = raw.get("calibration") or {}
        candidates_raw = calibration.get("candidates", "auto")
        candidates: tuple[int, ...] | None
        if candidates_raw == "auto" or candidates_raw is None:
            candidates = None
        elif isinstance(candidates_raw, list) and candidates_raw:
            candidates = tuple(sorted({int(value) for value in candidates_raw if int(value) > 0}))
            if not candidates:
                raise ControllerError("calibration.candidates ne contient aucun nombre valide")
        else:
            raise ControllerError("calibration.candidates doit valoir 'auto' ou être une liste d'entiers")

        timeout = raw.get("run_timeout_seconds")
        timeout_value = None if timeout in (None, 0, 0.0) else float(timeout)
        fixed_workers = raw.get("fixed_workers")
        fixed_workers_value = None if fixed_workers in (None, 0) else int(fixed_workers)
        if fixed_workers_value is not None and fixed_workers_value < 1:
            raise ControllerError("fixed_workers doit être >= 1")

        environment = raw.get("environment") or {}
        if not isinstance(environment, dict):
            raise ControllerError("environment doit être un objet JSON")

        return cls(
            source_path=source,
            campaign_id=configured_id,
            root_dir=root_dir,
            command=tuple(command),
            working_directory=workdir,
            environment={str(k): str(v) for k, v in environment.items()},
            seed_start=int(raw.get("seed_start", 1_000_000)),
            fixed_workers=fixed_workers_value,
            calibration_enabled=bool(calibration.get("enabled", True)),
            calibration_candidates=candidates,
            calibration_rounds=max(1, int(calibration.get("rounds", 1))),
            calibration_max_workers=(
                None
                if calibration.get("max_workers") in (None, 0)
                else max(1, int(calibration.get("max_workers")))
            ),
            run_timeout_seconds=timeout_value,
            min_free_disk_gb=max(0.0, float(raw.get("min_free_disk_gb", 5.0))),
            max_consecutive_failures=max(1, int(raw.get("max_consecutive_failures", 20))),
        )

    def with_campaign_id(self, campaign_id: str) -> "CampaignConfig":
        return replace(self, campaign_id=_safe_campaign_id(campaign_id))

    @property
    def campaign_dir(self) -> Path:
        return self.root_dir / self.campaign_id


@dataclass(frozen=True)
class CampaignPaths:
    base: Path
    running: Path
    completed: Path
    failed: Path
    calibration: Path
    state: Path
    manifest: Path
    machine: Path
    calibration_report: Path
    stop: Path
    lock: Path

    @classmethod
    def from_config(cls, config: CampaignConfig) -> "CampaignPaths":
        base = config.campaign_dir
        return cls(
            base=base,
            running=base / "running",
            completed=base / "completed",
            failed=base / "failed",
            calibration=base / "_calibration",
            state=base / "state.json",
            manifest=base / "manifest.json",
            machine=base / "machine.json",
            calibration_report=base / "calibration.json",
            stop=base / STOP_FILENAME,
            lock=base / LOCK_FILENAME,
        )

    def ensure(self) -> None:
        for path in (self.base, self.running, self.completed, self.failed, self.calibration):
            path.mkdir(parents=True, exist_ok=True)


def _pid_exists(pid: int) -> bool:
    if pid <= 0:
        return False

    if os.name == "nt":
        # os.kill(pid, 0) n'est pas un test d'existence sûr sous Windows :
        # les signaux hors CTRL_* passent par TerminateProcess. On interroge donc
        # le handle du processus sans lui envoyer de signal.
        import ctypes

        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        kernel32 = ctypes.windll.kernel32
        kernel32.SetLastError(0)
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if handle:
            kernel32.CloseHandle(handle)
            return True
        return int(kernel32.GetLastError()) == 5

    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


class CampaignLock:
    def __init__(self, path: Path):
        self.path = path
        self.owned = False

    def acquire(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        for _ in range(2):
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                try:
                    raw = _read_json(self.path)
                    pid = int(raw.get("pid", -1))
                except Exception:
                    pid = -1
                if _pid_exists(pid):
                    raise ControllerError(f"un contrôleur est déjà actif (pid={pid})")
                try:
                    self.path.unlink()
                except FileNotFoundError:
                    pass
                continue
            else:
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    json.dump({"pid": os.getpid(), "created_at": utc_now()}, handle)
                    handle.flush()
                    os.fsync(handle.fileno())
                self.owned = True
                return
        raise ControllerError("impossible d'acquérir le verrou du contrôleur")

    def release(self) -> None:
        if self.owned:
            try:
                self.path.unlink()
            except FileNotFoundError:
                pass
            self.owned = False

    def __enter__(self) -> "CampaignLock":
        self.acquire()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.release()


def auto_worker_candidates(logical_cpus: int, max_workers: int | None = None) -> list[int]:
    logical = max(1, int(logical_cpus))
    ceiling = min(logical, max_workers) if max_workers else logical
    values = {1, ceiling}
    power = 2
    while power < ceiling:
        values.add(power)
        power *= 2
    if ceiling >= 8:
        values.add(max(1, int(round(ceiling * 0.75))))
    if ceiling >= 4:
        values.add(max(1, int(round(ceiling * 0.5))))
    return sorted(value for value in values if 1 <= value <= ceiling)


def select_best_worker_count(samples: Iterable[dict[str, Any]]) -> int:
    valid = [item for item in samples if float(item.get("throughput_runs_per_second", 0.0)) > 0.0]
    if not valid:
        raise ControllerError("la calibration n'a produit aucun niveau valide")
    best_rate = max(float(item["throughput_runs_per_second"]) for item in valid)
    near_best = [
        item for item in valid
        if float(item["throughput_runs_per_second"]) >= best_rate * 0.98
    ]
    return min(int(item["workers"]) for item in near_best)


def request_stop(config: CampaignConfig) -> Path:
    paths = CampaignPaths.from_config(config)
    paths.ensure()
    payload = {
        "requested_at": utc_now(),
        "requested_by_pid": os.getpid(),
        "reason": "manual_stop",
    }
    _atomic_write_json(paths.stop, payload)
    return paths.stop


def load_status(config: CampaignConfig) -> dict[str, Any]:
    paths = CampaignPaths.from_config(config)
    if not paths.state.exists():
        return {
            "campaign_id": config.campaign_id,
            "state": "IDLE",
            "campaign_dir": str(paths.base),
            "stop_requested": paths.stop.exists(),
        }
    state = _read_json(paths.state)
    state["campaign_dir"] = str(paths.base)
    state["stop_requested"] = paths.stop.exists()
    return state


def _artifact_hashes(run_dir: Path) -> dict[str, str]:
    artifacts: dict[str, str] = {}
    for path in sorted(run_dir.rglob("*")):
        if not path.is_file() or path.name == "metadata.json":
            continue
        artifacts[path.relative_to(run_dir).as_posix()] = _sha256_file(path)
    return artifacts


def verify_campaign(config: CampaignConfig) -> dict[str, Any]:
    paths = CampaignPaths.from_config(config)
    errors: list[str] = []
    checked = 0
    if not paths.completed.exists():
        return {"ok": True, "checked_runs": 0, "errors": [], "campaign_dir": str(paths.base)}

    for run_dir in sorted(path for path in paths.completed.iterdir() if path.is_dir()):
        metadata_path = run_dir / "metadata.json"
        if not metadata_path.exists():
            errors.append(f"{run_dir.name}: metadata.json absent")
            continue
        try:
            metadata = _read_json(metadata_path)
        except Exception as exc:
            errors.append(f"{run_dir.name}: metadata illisible ({exc})")
            continue
        if metadata.get("status") != "completed":
            errors.append(f"{run_dir.name}: statut inattendu {metadata.get('status')!r}")
        expected = metadata.get("artifacts") or {}
        if not isinstance(expected, dict):
            errors.append(f"{run_dir.name}: table artifacts invalide")
            continue
        for relpath, expected_hash in expected.items():
            artifact = run_dir / relpath
            if not artifact.is_file():
                errors.append(f"{run_dir.name}: artifact absent {relpath}")
                continue
            actual = _sha256_file(artifact)
            if actual != expected_hash:
                errors.append(f"{run_dir.name}: SHA-256 invalide {relpath}")
        checked += 1

    if paths.manifest.exists():
        manifest = _read_json(paths.manifest)
        for item in manifest.get("completed_runs", []):
            rel = str(item["path"])
            metadata_path = paths.base / rel / "metadata.json"
            if not metadata_path.exists():
                errors.append(f"manifest: metadata absent {rel}")
                continue
            if _sha256_file(metadata_path) != item.get("metadata_sha256"):
                errors.append(f"manifest: hash metadata invalide {rel}")

    return {
        "ok": not errors,
        "checked_runs": checked,
        "errors": errors,
        "campaign_dir": str(paths.base),
    }


class CampaignController:
    def __init__(self, config: CampaignConfig):
        self.config = config
        self.paths = CampaignPaths.from_config(config)
        self.paths.ensure()
        self.machine = collect_machine_profile(self.paths.base)
        self.state: dict[str, Any] = {}
        self._recovery_queue: deque[int] = deque()

    def _write_state(self) -> None:
        _atomic_write_json(self.paths.state, self.state)

    def _initial_state(self) -> dict[str, Any]:
        return {
            "schema_version": STATE_VERSION,
            "campaign_id": self.config.campaign_id,
            "state": "IDLE",
            "created_at": utc_now(),
            "updated_at": utc_now(),
            "controller_pid": os.getpid(),
            "workers": None,
            "seed_start": self.config.seed_start,
            "next_seed": self.config.seed_start,
            "completed_runs": 0,
            "failed_runs": 0,
            "active_runs": 0,
            "consecutive_failures": 0,
            "stop_requested": False,
        }

    def _load_or_initialize_state(self) -> None:
        if self.paths.state.exists():
            self.state = _read_json(self.paths.state)
            if self.state.get("state") == "READY":
                raise ControllerError(
                    f"la campagne {self.config.campaign_id!r} est déjà finalisée; utilisez un nouvel identifiant"
                )
        else:
            self.state = self._initial_state()

        self.state["controller_pid"] = os.getpid()
        self.state["updated_at"] = utc_now()
        self.state["completed_runs"] = len([p for p in self.paths.completed.iterdir() if p.is_dir()])
        self.state["failed_runs"] = len([p for p in self.paths.failed.iterdir() if p.is_dir()])

        completed_seeds: list[int] = []
        for run_dir in self.paths.completed.iterdir():
            metadata_path = run_dir / "metadata.json"
            if not metadata_path.exists():
                continue
            try:
                completed_seeds.append(int(_read_json(metadata_path)["seed"]))
            except Exception:
                pass
        if completed_seeds:
            self.state["next_seed"] = max(
                int(self.state.get("next_seed", self.config.seed_start)),
                max(completed_seeds) + 1,
            )

        self._recover_interrupted()
        self._write_state()

    def _recover_interrupted(self) -> None:
        interrupted = [p for p in self.paths.running.iterdir() if p.is_dir()]
        for run_dir in interrupted:
            seed: int | None = None
            metadata_path = run_dir / "metadata.json"
            if metadata_path.exists():
                try:
                    seed = int(_read_json(metadata_path).get("seed"))
                except Exception:
                    seed = None
            destination = self.paths.failed / f"{run_dir.name}.interrupted.{int(time.time() * 1000)}"
            try:
                os.replace(run_dir, destination)
            except OSError:
                shutil.move(str(run_dir), str(destination))
            if seed is not None:
                self._recovery_queue.append(seed)

        if self.state.get("state") == "CALIBRATING":
            shutil.rmtree(self.paths.calibration, ignore_errors=True)
            self.paths.calibration.mkdir(parents=True, exist_ok=True)

    def _check_disk(self) -> None:
        usage = shutil.disk_usage(self.paths.base)
        free_gb = usage.free / (1024 ** 3)
        self.state["disk_free_gb"] = round(free_gb, 3)
        if free_gb < self.config.min_free_disk_gb:
            raise ControllerError(
                f"espace disque libre insuffisant: {free_gb:.2f} Gio < {self.config.min_free_disk_gb:.2f} Gio"
            )

    def _render_command(self, seed: int, run_dir: Path, calibration: bool) -> list[str]:
        context = {
            "python": sys.executable,
            "seed": str(seed),
            "run_dir": str(run_dir),
            "campaign_dir": str(self.paths.base),
            "campaign_id": self.config.campaign_id,
            "calibration": "1" if calibration else "0",
        }
        rendered: list[str] = []
        for arg in self.config.command:
            try:
                rendered.append(arg.format_map(context))
            except KeyError as exc:
                raise ControllerError(f"placeholder inconnu dans command: {exc}") from exc
        return rendered

    def _unique_run_dir(self, parent: Path, seed: int) -> Path:
        base_name = f"seed_{seed:012d}"
        candidate = parent / base_name
        attempt = 1
        while candidate.exists():
            attempt += 1
            candidate = parent / f"{base_name}_attempt_{attempt}"
        candidate.mkdir(parents=True, exist_ok=False)
        return candidate

    def _execute_run(
        self,
        seed: int,
        parent: Path,
        completed_parent: Path,
        failed_parent: Path,
        calibration: bool,
    ) -> dict[str, Any]:
        run_dir = self._unique_run_dir(parent, seed)
        started = time.monotonic()
        command = self._render_command(seed, run_dir, calibration)
        metadata = {
            "schema_version": 1,
            "campaign_id": self.config.campaign_id,
            "seed": seed,
            "status": "running",
            "calibration": calibration,
            "started_at": utc_now(),
            "command": command,
            "working_directory": str(self.config.working_directory),
            "controller_pid": os.getpid(),
        }
        _atomic_write_json(run_dir / "metadata.json", metadata)

        env = os.environ.copy()
        env.update(self.config.environment)
        env.update(
            {
                "PROJECT_C_CAMPAIGN_ID": self.config.campaign_id,
                "PROJECT_C_CAMPAIGN_DIR": str(self.paths.base),
                "PROJECT_C_RUN_DIR": str(run_dir),
                "PROJECT_C_SEED": str(seed),
                "PROJECT_C_CALIBRATION": "1" if calibration else "0",
            }
        )

        stdout_path = run_dir / "stdout.log"
        stderr_path = run_dir / "stderr.log"
        exit_code: int
        timed_out = False
        error: str | None = None

        try:
            with stdout_path.open("wb") as stdout, stderr_path.open("wb") as stderr:
                result = subprocess.run(
                    command,
                    cwd=self.config.working_directory,
                    env=env,
                    stdin=subprocess.DEVNULL,
                    stdout=stdout,
                    stderr=stderr,
                    timeout=self.config.run_timeout_seconds,
                    check=False,
                )
            exit_code = int(result.returncode)
        except subprocess.TimeoutExpired:
            exit_code = -124
            timed_out = True
            error = "timeout"
        except Exception as exc:
            exit_code = -125
            error = f"{type(exc).__name__}: {exc}"

        duration = max(0.0, time.monotonic() - started)
        success = exit_code == 0
        metadata.update(
            {
                "status": "completed" if success else "failed",
                "finished_at": utc_now(),
                "duration_seconds": duration,
                "exit_code": exit_code,
                "timed_out": timed_out,
                "error": error,
                "artifacts": _artifact_hashes(run_dir),
            }
        )
        _atomic_write_json(run_dir / "metadata.json", metadata)

        destination_root = completed_parent if success else failed_parent
        destination = destination_root / run_dir.name
        if destination.exists():
            destination = destination_root / f"{run_dir.name}.{int(time.time() * 1000)}"
        try:
            os.replace(run_dir, destination)
        except OSError:
            shutil.move(str(run_dir), str(destination))

        return {
            "seed": seed,
            "success": success,
            "duration_seconds": duration,
            "path": str(destination),
            "exit_code": exit_code,
        }

    def _calibrate_candidate(self, workers: int, seed_cursor: int) -> tuple[dict[str, Any], int]:
        level_root = self.paths.calibration / f"workers_{workers}"
        running = level_root / "running"
        completed = level_root / "completed"
        failed = level_root / "failed"
        for path in (running, completed, failed):
            path.mkdir(parents=True, exist_ok=True)

        count = workers * self.config.calibration_rounds
        seeds = list(range(seed_cursor, seed_cursor + count))
        start = time.monotonic()
        results: list[dict[str, Any]] = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as executor:
            futures = [
                executor.submit(self._execute_run, seed, running, completed, failed, True)
                for seed in seeds
            ]
            for future in concurrent.futures.as_completed(futures):
                results.append(future.result())
        elapsed = max(time.monotonic() - start, 1e-9)
        successes = sum(1 for result in results if result["success"])
        failures = len(results) - successes
        sample = {
            "workers": workers,
            "runs": len(results),
            "successes": successes,
            "failures": failures,
            "wall_seconds": elapsed,
            "throughput_runs_per_second": successes / elapsed,
            "mean_run_seconds": (
                sum(float(result["duration_seconds"]) for result in results) / len(results)
                if results
                else None
            ),
        }
        return sample, seed_cursor + count

    def _calibrate(self) -> int:
        logical = int(self.machine.get("logical_cpu_count") or os.cpu_count() or 1)
        candidates = (
            list(self.config.calibration_candidates)
            if self.config.calibration_candidates
            else auto_worker_candidates(logical, self.config.calibration_max_workers)
        )
        if self.config.calibration_max_workers:
            candidates = [w for w in candidates if w <= self.config.calibration_max_workers]
        if not candidates:
            candidates = [1]

        self.state.update({"state": "CALIBRATING", "updated_at": utc_now()})
        self._write_state()

        samples: list[dict[str, Any]] = []
        seed_cursor = 0
        for workers in candidates:
            if self.paths.stop.exists():
                break
            self._check_disk()
            sample, seed_cursor = self._calibrate_candidate(workers, seed_cursor)
            samples.append(sample)
            self.state["calibration_last_workers"] = workers
            self.state["updated_at"] = utc_now()
            self._write_state()

        if self.paths.stop.exists():
            report = {
                "created_at": utc_now(),
                "interrupted_by_manual_stop": True,
                "samples": samples,
                "selected_workers": None,
            }
            _atomic_write_json(self.paths.calibration_report, report)
            return 0

        selected = select_best_worker_count(samples)
        report = {
            "created_at": utc_now(),
            "interrupted_by_manual_stop": False,
            "logical_cpu_count": logical,
            "samples": samples,
            "selected_workers": selected,
            "selection_rule": "smallest worker count within 98% of best measured throughput",
        }
        _atomic_write_json(self.paths.calibration_report, report)
        shutil.rmtree(self.paths.calibration, ignore_errors=True)
        self.paths.calibration.mkdir(parents=True, exist_ok=True)
        return selected

    def _finalize(self, reason: str = "manual_stop") -> None:
        completed_runs: list[dict[str, Any]] = []
        for run_dir in sorted(path for path in self.paths.completed.iterdir() if path.is_dir()):
            metadata_path = run_dir / "metadata.json"
            if not metadata_path.exists():
                continue
            completed_runs.append(
                {
                    "path": run_dir.relative_to(self.paths.base).as_posix(),
                    "metadata_sha256": _sha256_file(metadata_path),
                }
            )

        manifest = {
            "schema_version": 1,
            "campaign_id": self.config.campaign_id,
            "finalized_at": utc_now(),
            "finalization_reason": reason,
            "machine_sha256": _sha256_file(self.paths.machine) if self.paths.machine.exists() else None,
            "calibration_sha256": (
                _sha256_file(self.paths.calibration_report)
                if self.paths.calibration_report.exists()
                else None
            ),
            "completed_count": len(completed_runs),
            "failed_count": len([p for p in self.paths.failed.iterdir() if p.is_dir()]),
            "completed_runs": completed_runs,
        }
        _atomic_write_json(self.paths.manifest, manifest)
        self.state.update(
            {
                "state": "READY",
                "updated_at": utc_now(),
                "finished_at": utc_now(),
                "active_runs": 0,
                "completed_runs": manifest["completed_count"],
                "failed_runs": manifest["failed_count"],
                "stop_requested": self.paths.stop.exists(),
                "finalization_reason": reason,
            }
        )
        self._write_state()

    def run(self) -> dict[str, Any]:
        with CampaignLock(self.paths.lock):
            _atomic_write_json(self.paths.machine, self.machine)
            self._load_or_initialize_state()

            if self.paths.stop.exists():
                self.state.update(
                    {"state": "DRAINING", "stop_requested": True, "updated_at": utc_now()}
                )
                self._write_state()
                self._finalize("manual_stop_before_start")
                return self.state

            if self.config.fixed_workers:
                workers = self.config.fixed_workers
            elif self.config.calibration_enabled and not self.paths.calibration_report.exists():
                workers = self._calibrate()
                if workers == 0:
                    self.state.update(
                        {"state": "DRAINING", "stop_requested": True, "updated_at": utc_now()}
                    )
                    self._write_state()
                    self._finalize("manual_stop_during_calibration")
                    return self.state
            elif self.config.calibration_enabled:
                report = _read_json(self.paths.calibration_report)
                workers = int(report["selected_workers"])
            else:
                workers = int(self.machine.get("logical_cpu_count") or os.cpu_count() or 1)

            workers = max(1, workers)
            self.state.update(
                {
                    "state": "RUNNING",
                    "workers": workers,
                    "stop_requested": False,
                    "updated_at": utc_now(),
                }
            )
            self._write_state()

            next_seed = max(int(self.state.get("next_seed", self.config.seed_start)), self.config.seed_start)
            active: dict[concurrent.futures.Future[dict[str, Any]], int] = {}
            consecutive_failures = int(self.state.get("consecutive_failures", 0))

            try:
                with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as executor:
                    while True:
                        stop_requested = self.paths.stop.exists()
                        if stop_requested and self.state.get("state") != "DRAINING":
                            self.state.update(
                                {
                                    "state": "DRAINING",
                                    "stop_requested": True,
                                    "updated_at": utc_now(),
                                }
                            )
                            self._write_state()

                        if not stop_requested:
                            self._check_disk()
                            while len(active) < workers:
                                if self._recovery_queue:
                                    seed = self._recovery_queue.popleft()
                                else:
                                    seed = next_seed
                                    next_seed += 1
                                future = executor.submit(
                                    self._execute_run,
                                    seed,
                                    self.paths.running,
                                    self.paths.completed,
                                    self.paths.failed,
                                    False,
                                )
                                active[future] = seed
                            self.state.update(
                                {
                                    "next_seed": next_seed,
                                    "active_runs": len(active),
                                    "updated_at": utc_now(),
                                }
                            )
                            self._write_state()

                        if not active:
                            if stop_requested:
                                break
                            time.sleep(0.05)
                            continue

                        done, _ = concurrent.futures.wait(
                            tuple(active),
                            timeout=0.5,
                            return_when=concurrent.futures.FIRST_COMPLETED,
                        )
                        if not done:
                            continue

                        for future in done:
                            active.pop(future, None)
                            result = future.result()
                            if result["success"]:
                                consecutive_failures = 0
                            else:
                                consecutive_failures += 1

                        self.state.update(
                            {
                                "next_seed": next_seed,
                                "completed_runs": len([p for p in self.paths.completed.iterdir() if p.is_dir()]),
                                "failed_runs": len([p for p in self.paths.failed.iterdir() if p.is_dir()]),
                                "active_runs": len(active),
                                "consecutive_failures": consecutive_failures,
                                "updated_at": utc_now(),
                            }
                        )
                        self._write_state()

                        if consecutive_failures >= self.config.max_consecutive_failures:
                            raise ControllerError(
                                f"{consecutive_failures} runs consécutifs ont échoué; arrêt de sécurité"
                            )

                self._finalize("manual_stop")
                return self.state
            except BaseException as exc:
                self.state.update(
                    {
                        "state": "FAILED",
                        "updated_at": utc_now(),
                        "active_runs": len(active),
                        "error": f"{type(exc).__name__}: {exc}",
                    }
                )
                self._write_state()
                raise
