from __future__ import annotations
import argparse, json, shutil, sqlite3
from pathlib import Path


def sqlite_backup(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        raise FileExistsError(f"Destination déjà présente : {destination}")
    src=sqlite3.connect(f"file:{source.resolve()}?mode=ro", uri=True)
    dst=sqlite3.connect(destination)
    try:
        src.backup(dst)
        row=dst.execute("PRAGMA integrity_check").fetchone()
        if row is None or row[0] != "ok":
            raise RuntimeError(f"integrity_check a échoué : {row}")
    finally:
        dst.close(); src.close()


def pending_jobs(db: Path) -> list[tuple]:
    con=sqlite3.connect(db)
    try:
        tables={r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if 'llm_jobs' not in tables:
            return []
        return list(con.execute("SELECT job_id, status FROM llm_jobs WHERE status IN ('pending','exported')"))
    finally:
        con.close()


def main() -> int:
    p=argparse.ArgumentParser(description="Migration sûre d'une instance Projet N v0.8.4 vers Projet C v0.1")
    p.add_argument('--legacy-root', type=Path, required=True)
    p.add_argument('--project-c-root', type=Path, required=True)
    p.add_argument('--entity-id', default='nora')
    args=p.parse_args()
    legacy=args.legacy_root.resolve(); target=args.project_c_root.resolve(); eid=args.entity_id
    src_db=legacy/'data'/f'{eid}.db'; src_router=legacy/'data'/'router.db'
    if not src_db.exists(): raise FileNotFoundError(src_db)
    jobs=pending_jobs(src_db)
    if jobs:
        raise RuntimeError("Migration refusée : jobs LLM pending/exported présents. Arrête les runtimes/workers et termine ou annule ces jobs : " + repr(jobs))
    dst_db=target/'entities'/eid/'data'/'entity.db'
    sqlite_backup(src_db,dst_db)
    if src_router.exists() and not (target/'runtime/la_poste/router.db').exists():
        sqlite_backup(src_router,target/'runtime/la_poste/router.db')
    # Préserver le secret de mailbox si disponible : il authentifie les jobs hérités déjà archivés.
    old_secret=legacy/'runtime'/'llm'/eid/'.codec_secret'
    new_secret=target/'runtime'/'llm_work'/eid/'.codec_secret'
    if old_secret.exists() and not new_secret.exists():
        new_secret.parent.mkdir(parents=True,exist_ok=True); shutil.copy2(old_secret,new_secret)
    print(json.dumps({'migrated_entity':eid,'database':str(dst_db),'source':'Projet N v0.8.4','target':'Projet C v0.1'},indent=2,ensure_ascii=False))
    return 0

if __name__=='__main__':
    raise SystemExit(main())
