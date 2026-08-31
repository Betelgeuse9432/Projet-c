"use strict";

const HISTORY_CHUNK = 50;
const BOTTOM_THRESHOLD = 96;
const TOP_LOAD_THRESHOLD = 80;

const state = {
    principalId: null,
    conversations: [],
    activeConversation: null,
    renderedMessages: new Set(),
    historyLimit: HISTORY_CHUNK,
    hasMore: false,
    loadingOlder: false,
    unseenMessages: 0,
};

const elements = {
    app: document.getElementById("app"),
    sidebarToggle: document.getElementById("sidebar-toggle"),
    conversationList: document.getElementById("conversation-list"),
    chatAvatar: document.getElementById("chat-avatar"),
    chatTitle: document.getElementById("chat-title"),
    chatStatus: document.getElementById("chat-status"),
    messageArea: document.getElementById("message-area"),
    messageList: document.getElementById("message-list"),
    historyLoader: document.getElementById("history-loader"),
    messageForm: document.getElementById("message-form"),
    messageInput: document.getElementById("message-input"),
    sendButton: document.getElementById("send-button"),
    newMessageJump: document.getElementById("new-message-jump"),
};

async function requestJSON(url, options = {}) {
    const response = await fetch(url, options);
    let payload = null;
    try {
        payload = await response.json();
    } catch {
        payload = null;
    }
    if (!response.ok) {
        throw new Error(payload?.error ?? `Erreur HTTP ${response.status}`);
    }
    return payload;
}

function initials(name) {
    const cleaned = String(name ?? "").trim();
    return cleaned ? cleaned.charAt(0).toUpperCase() : "?";
}

function setAvatar(element, name, avatarUrl) {
    element.style.backgroundImage = "";
    element.style.backgroundSize = "cover";
    element.style.backgroundPosition = "center";
    element.textContent = initials(name);

    if (avatarUrl) {
        element.style.backgroundImage = `url(${JSON.stringify(String(avatarUrl)).slice(1, -1)})`;
        element.textContent = "";
    }
}

function renderConversationList() {
    elements.conversationList.replaceChildren();

    for (const conversation of state.conversations) {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "conversation";
        if (state.activeConversation?.id === conversation.id) {
            button.classList.add("active");
        }

        const avatar = document.createElement("div");
        avatar.className = "conversation-avatar";
        setAvatar(avatar, conversation.name, conversation.avatar_url);

        const copy = document.createElement("div");
        copy.className = "conversation-copy";

        const name = document.createElement("div");
        name.className = "conversation-name";
        name.textContent = conversation.name;

        const subtitle = document.createElement("div");
        subtitle.className = "conversation-subtitle";
        subtitle.textContent = conversation.subtitle ?? "";

        copy.append(name, subtitle);
        button.append(avatar, copy);
        button.addEventListener("click", () => selectConversation(conversation));
        elements.conversationList.append(button);
    }
}

function resetMessageState() {
    state.renderedMessages.clear();
    state.historyLimit = HISTORY_CHUNK;
    state.hasMore = false;
    state.loadingOlder = false;
    state.unseenMessages = 0;
    elements.newMessageJump.hidden = true;
    elements.messageList.replaceChildren();
}

async function selectConversation(conversation) {
    state.activeConversation = conversation;
    resetMessageState();

    elements.chatTitle.textContent = conversation.name;
    elements.chatStatus.textContent = conversation.subtitle ?? "";
    setAvatar(elements.chatAvatar, conversation.name, conversation.avatar_url);
    renderConversationList();

    elements.messageList.innerHTML = '<div class="empty-state">Chargement…</div>';

    try {
        await loadInitialHistory();
    } catch (error) {
        elements.messageList.innerHTML = `<div class="error-state">${escapeHTML(error.message)}</div>`;
    }
}

async function loadInitialHistory() {
    const conversation = state.activeConversation;
    if (!conversation) return;

    const page = await requestJSON(
        `/api/history?channel_id=${encodeURIComponent(conversation.id)}&limit=${HISTORY_CHUNK}`
    );

    if (state.activeConversation?.id !== conversation.id) return;

    elements.messageList.replaceChildren();
    for (const message of page.messages ?? []) {
        appendMessage(message, { scroll: false });
    }

    state.hasMore = Boolean(page.has_more);
    if ((page.messages ?? []).length === 0) {
        elements.messageList.innerHTML = '<div class="empty-state">Aucun message pour le moment.</div>';
    }

    requestAnimationFrame(scrollToBottom);
}

async function loadOlderMessages() {
    if (state.loadingOlder || !state.hasMore || !state.activeConversation) return;

    state.loadingOlder = true;
    elements.historyLoader.hidden = false;

    const conversationId = state.activeConversation.id;
    const previousHeight = elements.messageArea.scrollHeight;
    const previousTop = elements.messageArea.scrollTop;
    const nextLimit = state.historyLimit + HISTORY_CHUNK;

    try {
        const page = await requestJSON(
            `/api/history?channel_id=${encodeURIComponent(conversationId)}&limit=${nextLimit}`
        );

        if (state.activeConversation?.id !== conversationId) return;

        const older = (page.messages ?? []).filter(
            message => !state.renderedMessages.has(message.id)
        );

        if (older.length) {
            const fragment = document.createDocumentFragment();
            for (const message of older) {
                state.renderedMessages.add(message.id);
                fragment.append(createMessageNode(message));
            }
            elements.messageList.prepend(fragment);

            const newHeight = elements.messageArea.scrollHeight;
            elements.messageArea.scrollTop = previousTop + (newHeight - previousHeight);
        }

        state.historyLimit = nextLimit;
        state.hasMore = Boolean(page.has_more);
    } finally {
        state.loadingOlder = false;
        elements.historyLoader.hidden = true;
    }
}

function createMessageNode(message) {
    const outgoing = message.sender_id === state.principalId;

    const row = document.createElement("div");
    row.className = `message-row ${outgoing ? "outgoing" : "incoming"}`;
    row.dataset.messageId = message.id;

    const wrapper = document.createElement("div");
    wrapper.className = "message";

    const sender = document.createElement("div");
    sender.className = "message-sender";
    sender.textContent = message.sender_name ?? message.sender_id;

    const bubble = document.createElement("div");
    bubble.className = "message-bubble";
    bubble.textContent = message.content;

    const time = document.createElement("div");
    time.className = "message-time";
    time.textContent = formatTime(message.created_at);

    wrapper.append(sender, bubble, time);
    row.append(wrapper);
    return row;
}

function appendMessage(message, { scroll = true } = {}) {
    if (!message?.id || state.renderedMessages.has(message.id)) return;

    const empty = elements.messageList.querySelector(".empty-state");
    if (empty) empty.remove();

    state.renderedMessages.add(message.id);
    elements.messageList.append(createMessageNode(message));
    if (scroll) scrollToBottom();
}

function isNearBottom() {
    const distance =
        elements.messageArea.scrollHeight
        - elements.messageArea.scrollTop
        - elements.messageArea.clientHeight;
    return distance <= BOTTOM_THRESHOLD;
}

function scrollToBottom() {
    elements.messageArea.scrollTop = elements.messageArea.scrollHeight;
    state.unseenMessages = 0;
    elements.newMessageJump.hidden = true;
}

function updateNewMessageButton() {
    if (state.unseenMessages <= 0) {
        elements.newMessageJump.hidden = true;
        return;
    }
    elements.newMessageJump.textContent =
        state.unseenMessages === 1
            ? "↓ Nouveau message"
            : `↓ ${state.unseenMessages} nouveaux messages`;
    elements.newMessageJump.hidden = false;
}

async function sendMessage() {
    const conversation = state.activeConversation;
    const content = elements.messageInput.value;
    if (!conversation || !content.trim()) return;

    elements.messageInput.value = "";
    resizeInput();

    try {
        const message = await requestJSON("/api/messages", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ channel_id: conversation.id, content }),
        });
        appendMessage(message);
        scrollToBottom();
    } catch (error) {
        elements.messageInput.value = content;
        resizeInput();
        window.alert(`Envoi impossible : ${error.message}`);
    }
}

function connectEvents() {
    const source = new EventSource("/api/events");

    source.onmessage = event => {
        let data;
        try {
            data = JSON.parse(event.data);
        } catch {
            return;
        }

        if (data.type !== "message" || !data.payload) return;
        const message = data.payload;
        if (message.channel_id !== state.activeConversation?.id) return;

        const keepPinned = isNearBottom();
        appendMessage(message, { scroll: false });

        if (keepPinned) {
            requestAnimationFrame(scrollToBottom);
        } else {
            state.unseenMessages += 1;
            updateNewMessageButton();
        }
    };
}

async function loadSession() {
    const session = await requestJSON("/api/session");
    state.principalId = session.principal_id;
}

async function loadConversations() {
    state.conversations = await requestJSON("/api/conversations");
    renderConversationList();
    if (state.conversations.length) {
        await selectConversation(state.conversations[0]);
    }
}

function formatTime(value) {
    if (!value) return "";
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return "";
    return date.toLocaleTimeString("fr-BE", {
        hour: "2-digit",
        minute: "2-digit",
    });
}

function resizeInput() {
    const input = elements.messageInput;
    input.style.height = "auto";
    input.style.height = Math.min(input.scrollHeight, 180) + "px";
}

function escapeHTML(value) {
    const div = document.createElement("div");
    div.textContent = String(value ?? "");
    return div.innerHTML;
}

elements.sidebarToggle.addEventListener("click", () => {
    elements.app.classList.toggle("sidebar-collapsed");
});

elements.messageArea.addEventListener("scroll", () => {
    if (elements.messageArea.scrollTop <= TOP_LOAD_THRESHOLD) {
        loadOlderMessages().catch(() => {});
    }
    if (isNearBottom()) {
        state.unseenMessages = 0;
        elements.newMessageJump.hidden = true;
    }
});

elements.newMessageJump.addEventListener("click", scrollToBottom);

elements.messageForm.addEventListener("submit", event => {
    event.preventDefault();
    sendMessage();
});

elements.messageInput.addEventListener("keydown", event => {
    if (event.key === "Enter" && !event.shiftKey) {
        event.preventDefault();
        sendMessage();
    }
});

elements.messageInput.addEventListener("input", resizeInput);

(async function start() {
    try {
        await loadSession();
        await loadConversations();
        connectEvents();
    } catch (error) {
        elements.messageList.innerHTML = `<div class="error-state">Impossible de démarrer le chat : ${escapeHTML(error.message)}</div>`;
    }
})();
