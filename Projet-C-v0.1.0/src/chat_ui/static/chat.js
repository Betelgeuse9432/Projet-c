"use strict";

const state = {
    conversations: [],
    activeConversation: null,
    renderedMessages: new Set(),
};

const elements = {
    conversationList:
        document.getElementById("conversation-list"),

    chatAvatar:
        document.getElementById("chat-avatar"),

    chatTitle:
        document.getElementById("chat-title"),

    chatStatus:
        document.getElementById("chat-status"),

    messageArea:
        document.getElementById("message-area"),

    messageForm:
        document.getElementById("message-form"),

    messageInput:
        document.getElementById("message-input"),

    sendButton:
        document.getElementById("send-button"),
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
        const message =
            payload?.error ??
            `Erreur HTTP ${response.status}`;

        throw new Error(message);
    }

    return payload;
}


function initials(name) {
    const cleaned = String(name ?? "").trim();

    return cleaned
        ? cleaned.charAt(0).toUpperCase()
        : "?";
}


function renderConversationList() {
    elements.conversationList.replaceChildren();

    for (const conversation of state.conversations) {
        const button =
            document.createElement("button");

        button.type = "button";

        button.className = "conversation";

        if (
            state.activeConversation?.id
            === conversation.id
        ) {
            button.classList.add("active");
        }

        if (!conversation.enabled) {
            button.classList.add("disabled");
        }

        const avatar =
            document.createElement("div");

        avatar.className =
            "conversation-avatar";

        avatar.textContent =
            initials(conversation.name);

        const content =
            document.createElement("div");

        content.className =
            "conversation-content";

        const name =
            document.createElement("div");

        name.className =
            "conversation-name";

        name.textContent =
            conversation.name;

        const subtitle =
            document.createElement("div");

        subtitle.className =
            "conversation-subtitle";

        subtitle.textContent =
            conversation.subtitle ?? "";

        content.append(
            name,
            subtitle,
        );

        button.append(
            avatar,
            content,
        );

        button.addEventListener(
            "click",
            () => {
                selectConversation(
                    conversation
                );
            }
        );

        elements.conversationList.append(
            button
        );
    }
}


function setComposerEnabled(enabled) {
    elements.messageInput.disabled = !enabled;
    elements.sendButton.disabled = !enabled;

    elements.messageInput.placeholder =
        enabled
            ? "Écrire un message…"
            : "Conversation indisponible";
}


function showUnavailable(conversation) {
    elements.messageArea.innerHTML = `
        <div class="unavailable-state">
            <strong>${escapeHTML(conversation.name)}</strong>

            Ce canal est déjà prévu dans l'interface,
            mais il n'est pas encore activé.
        </div>
    `;

    setComposerEnabled(false);
}


async function selectConversation(conversation) {
    state.activeConversation = conversation;
    state.renderedMessages.clear();

    elements.chatTitle.textContent =
        conversation.name;

    elements.chatStatus.textContent =
        conversation.subtitle ?? "";

    elements.chatAvatar.textContent =
        initials(conversation.name);

    renderConversationList();

    if (!conversation.enabled) {
        showUnavailable(conversation);
        return;
    }

    setComposerEnabled(true);

    elements.messageArea.innerHTML = `
        <div class="empty-state">
            Chargement…
        </div>
    `;

    try {
        const history = await requestJSON(
            "/api/history?channel_id="
            + encodeURIComponent(
                conversation.id
            )
        );

        elements.messageArea.replaceChildren();

        for (const message of history) {
            appendMessage(
                message,
                false
            );
        }

        if (history.length === 0) {
            elements.messageArea.innerHTML = `
                <div class="empty-state">
                    Aucun message pour le moment.
                </div>
            `;
        }

        scrollToBottom();

    } catch (error) {
        elements.messageArea.innerHTML = `
            <div class="error-state">
                ${escapeHTML(error.message)}
            </div>
        `;
    }
}


function appendMessage(
    message,
    shouldScroll = true
) {
    if (!message?.id) {
        return;
    }

    if (
        state.renderedMessages.has(
            message.id
        )
    ) {
        return;
    }

    state.renderedMessages.add(
        message.id
    );

    const empty =
        elements.messageArea.querySelector(
            ".empty-state"
        );

    if (empty) {
        empty.remove();
    }

    const outgoing =
        message.sender_id === "horizon";

    const row =
        document.createElement("div");

    row.className =
        "message-row "
        + (
            outgoing
                ? "outgoing"
                : "incoming"
        );

    const wrapper =
        document.createElement("div");

    wrapper.className = "message";

    const sender =
        document.createElement("div");

    sender.className =
        "message-sender";

    sender.textContent =
        message.sender_name
        ?? message.sender_id;

    const bubble =
        document.createElement("div");

    bubble.className =
        "message-bubble";

    bubble.textContent =
        message.content;

    const time =
        document.createElement("div");

    time.className =
        "message-time";

    time.textContent =
        formatTime(
            message.created_at
        );

    wrapper.append(
        sender,
        bubble,
        time,
    );

    row.append(wrapper);

    elements.messageArea.append(row);

    if (shouldScroll) {
        scrollToBottom();
    }
}


async function sendMessage() {
    const conversation =
        state.activeConversation;

    if (
        !conversation
        || !conversation.enabled
    ) {
        return;
    }

    const content =
        elements.messageInput
            .value
            .trim();

    if (!content) {
        return;
    }

    elements.messageInput.value = "";
    resizeInput();

    try {
        const message = await requestJSON(
            "/api/messages",
            {
                method: "POST",

                headers: {
                    "Content-Type":
                        "application/json",
                },

                body: JSON.stringify({
                    channel_id:
                        conversation.id,

                    content,
                }),
            }
        );

        appendMessage(message);

    } catch (error) {
        elements.messageInput.value =
            content;

        resizeInput();

        window.alert(
            "Envoi impossible : "
            + error.message
        );
    }
}


function connectEvents() {
    const source =
        new EventSource("/api/events");

    source.onmessage = event => {
        let data;

        try {
            data =
                JSON.parse(event.data);
        } catch {
            return;
        }

        if (
            data.type !== "message"
            || !data.payload
        ) {
            return;
        }

        const message = data.payload;

        if (
            message.channel_id
            === state.activeConversation?.id
        ) {
            appendMessage(message);
        }
    };

    source.onerror = () => {
        /*
         * EventSource se reconnecte
         * automatiquement.
         */
    };
}


async function loadConversations() {
    state.conversations =
        await requestJSON(
            "/api/conversations"
        );

    renderConversationList();

    const firstEnabled =
        state.conversations.find(
            conversation =>
                conversation.enabled
        );

    if (firstEnabled) {
        await selectConversation(
            firstEnabled
        );
    }
}


function formatTime(value) {
    if (!value) {
        return "";
    }

    const date = new Date(value);

    if (
        Number.isNaN(
            date.getTime()
        )
    ) {
        return "";
    }

    return date.toLocaleTimeString(
        "fr-BE",
        {
            hour: "2-digit",
            minute: "2-digit",
        }
    );
}


function resizeInput() {
    const input =
        elements.messageInput;

    input.style.height = "auto";

    input.style.height =
        Math.min(
            input.scrollHeight,
            160
        ) + "px";
}


function scrollToBottom() {
    elements.messageArea.scrollTop =
        elements.messageArea.scrollHeight;
}


function escapeHTML(value) {
    const div =
        document.createElement("div");

    div.textContent =
        String(value ?? "");

    return div.innerHTML;
}


elements.messageForm.addEventListener(
    "submit",
    event => {
        event.preventDefault();
        sendMessage();
    }
);


elements.messageInput.addEventListener(
    "keydown",
    event => {
        if (
            event.key === "Enter"
            && !event.shiftKey
        ) {
            event.preventDefault();
            sendMessage();
        }
    }
);


elements.messageInput.addEventListener(
    "input",
    resizeInput
);


(async function start() {
    try {
        await loadConversations();
        connectEvents();
    } catch (error) {
        elements.messageArea.innerHTML = `
            <div class="error-state">
                Impossible de démarrer le chat :
                ${escapeHTML(error.message)}
            </div>
        `;
    }
})();