const chatArea = document.getElementById('chat-area');
const messageStream = document.getElementById('message-stream');
const messageInput = document.getElementById('message-input');
const sendBtn = document.getElementById('send-btn');
const typingIndicator = document.getElementById('typing-indicator');
const sidebar = document.getElementById('sidebar');
const backBtn = document.getElementById('back-btn');
const activeChatName = document.getElementById('active-chat-name');
const activeChatDesc = document.getElementById('active-chat-desc');
const activeChatAvatar = document.getElementById('active-chat-avatar');

// Initial session setup
let sessionPhone = "+910000000000"; // Default Pre-Care
let chatHistories = {}; // Store chat histories per phone number

// Format timestamp
function getTime() {
    const now = new Date();
    return now.getHours().toString().padStart(2, '0') + ':' + now.getMinutes().toString().padStart(2, '0');
}

// Simple WhatsApp text formatting (*bold*, _italic_, ```code```)
function formatWhatsAppText(text) {
    if (!text) return "";
    let html = text
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/\n/g, '<br>');
    
    html = html.replace(/\*(.*?)\*/g, '<strong style="font-weight: 600;">$1</strong>');
    html = html.replace(/_(.*?)_/g, '<em>$1</em>');
    html = html.replace(/```(.*?)```/g, '<code style="background:#f0f0f0; padding:2px 4px; border-radius:3px;">$1</code>');
    
    // Auto-link URLs
    html = html.replace(/(https?:\/\/[^\s]+)/g, '<a href="$1" target="_blank" style="color: #00a884; text-decoration: none;">$1</a>');
    
    return html;
}

// Scroll to bottom
function scrollToBottom() {
    messageStream.scrollTop = messageStream.scrollHeight;
}

// Switch Chat
window.switchChat = function(phone, name, avatarHtml, desc) {
    // 1. Update UI Selection
    document.querySelectorAll('.chat-list-item').forEach(el => el.classList.remove('active'));
    event.currentTarget.classList.add('active');

    // 2. Update Header
    activeChatName.textContent = name;
    activeChatDesc.textContent = desc;
    
    // Render correct avatar HTML in header
    if (avatarHtml.includes('.png') || avatarHtml.includes('.jpg')) {
        activeChatAvatar.innerHTML = `<img src="${avatarHtml}" alt="${name}">`;
    } else {
        const bgClass = event.currentTarget.querySelector('.avatar').className;
        activeChatAvatar.innerHTML = `<div class="${bgClass}" style="width:100%; height:100%; display:flex; align-items:center; justify-content:center; color:white; font-size:18px;">${avatarHtml}</div>`;
    }

    // 3. Handle Group Settings Button
    const groupSettingsBtn = document.getElementById('group-settings-btn');
    if (phone === 'group_all') {
        groupSettingsBtn.style.display = 'flex';
    } else {
        groupSettingsBtn.style.display = 'none';
    }

    // 4. Update Session and Clear Chat
    sessionPhone = phone;
    
    // Clear chat area except for encryption banner
    const banner = messageStream.querySelector('.encryption-banner-container');
    messageStream.innerHTML = '';
    if (banner) messageStream.appendChild(banner.cloneNode(true));

    // Restore history if it exists
    if (chatHistories[sessionPhone]) {
        chatHistories[sessionPhone].forEach(msg => {
            messageStream.appendChild(msg);
        });
    } else {
        chatHistories[sessionPhone] = [];
    }
    
    scrollToBottom();

    // 5. Handle Mobile View
    if (window.innerWidth <= 768) {
        document.body.classList.add('chat-active');
    }
};

// Back Button for Mobile
backBtn.addEventListener('click', () => {
    document.body.classList.remove('chat-active');
});

// Group Modal Logic
const groupModal = document.getElementById('group-modal');
const groupSettingsBtn = document.getElementById('group-settings-btn');
const closeModalBtn = document.getElementById('close-modal-btn');

if (groupSettingsBtn) {
    groupSettingsBtn.addEventListener('click', () => {
        groupModal.style.display = 'flex';
    });
}
if (closeModalBtn) {
    closeModalBtn.addEventListener('click', () => {
        groupModal.style.display = 'none';
    });
}
window.addEventListener('click', (e) => {
    if (e.target === groupModal) {
        groupModal.style.display = 'none';
    }
});

// Context Menu (Delete)
const contextMenu = document.getElementById('context-menu');
let messageToDelete = null;

document.addEventListener('contextmenu', (e) => {
    const bubble = e.target.closest('.bubble');
    if (bubble) {
        e.preventDefault();
        messageToDelete = bubble;
        contextMenu.style.display = 'block';
        contextMenu.style.left = e.pageX + 'px';
        contextMenu.style.top = e.pageY + 'px';
    } else {
        contextMenu.style.display = 'none';
    }
});

document.addEventListener('click', () => {
    contextMenu.style.display = 'none';
});

document.getElementById('btn-delete-for-me').addEventListener('click', () => {
    if (messageToDelete) {
        messageToDelete.closest('.message').remove();
    }
});

document.getElementById('btn-delete-for-everyone').addEventListener('click', () => {
    if (messageToDelete) {
        const msgContainer = messageToDelete.closest('.message');
        const isUser = msgContainer.classList.contains('user');
        
        msgContainer.innerHTML = `
            <div class="bubble">
                <div class="deleted-message">
                    <i data-lucide="slash"></i> This message was deleted
                </div>
                <div class="timestamp">${getTime()}</div>
            </div>
        `;
        lucide.createIcons(); // Re-render the slash icon
    }
});


// Render User Message
function appendUserMessage(text) {
    const div = document.createElement('div');
    div.className = 'message user';
    div.innerHTML = `
        <div class="bubble">
            ${formatWhatsAppText(text)}
            <div class="timestamp">${getTime()} <i data-lucide="check-check"></i></div>
        </div>
    `;
    messageStream.appendChild(div);
    lucide.createIcons();
    
    // Save to history
    if (!chatHistories[sessionPhone]) chatHistories[sessionPhone] = [];
    chatHistories[sessionPhone].push(div.cloneNode(true));
    
    scrollToBottom();
}

// Render Bot Message
function appendBotMessage(payload) {
    const div = document.createElement('div');
    div.className = 'message bot';
    
    let bubbleContent = '';

    // Handle Text
    if (payload.type === 'text') {
        bubbleContent = formatWhatsAppText(payload.text.body);
    } 
    // Handle Image
    else if (payload.type === 'image') {
        const url = payload.image.link;
        bubbleContent = `<img src="${url}" class="media-img" alt="Attachment">`;
        if (payload.image.caption) {
            bubbleContent += `<br>${formatWhatsAppText(payload.image.caption)}`;
        }
    }
    // Handle Interactive (List / Buttons)
    else if (payload.type === 'interactive') {
        const interactive = payload.interactive;
        
        if (interactive.header?.text) {
            bubbleContent += `<strong>${formatWhatsAppText(interactive.header.text)}</strong><br><br>`;
        }
        
        if (interactive.body?.text) {
            bubbleContent += `${formatWhatsAppText(interactive.body.text)}<br><br>`;
        }
        
        // Mock buttons
        if (interactive.type === 'button') {
            bubbleContent += `<div style="display:flex; flex-direction:column; gap:5px; margin-top:10px;">`;
            interactive.action.buttons.forEach(btn => {
                bubbleContent += `<button style="background:var(--wa-gray); color:var(--wa-teal-light); border:none; padding:8px; border-radius:5px; cursor:pointer; font-weight:600;" onclick="sendMessage('${btn.reply.title}')">${btn.reply.title}</button>`;
            });
            bubbleContent += `</div>`;
        }
        // Mock List
        else if (interactive.type === 'list') {
            bubbleContent += `<button style="background:var(--wa-teal-light); color:white; border:none; padding:10px; border-radius:5px; cursor:pointer; width:100%; font-weight:500;">${interactive.action.button}</button>`;
            bubbleContent += `<div style="font-size:11px; color:#888; margin-top:8px; text-align:center;">(List UI Mocked)</div>`;
        }
    }
    // Unknown type fallback
    else {
        bubbleContent = `<em>[Unsupported message type: ${payload.type}]</em>`;
    }

    div.innerHTML = `
        <div class="bubble">
            ${bubbleContent}
            <div class="timestamp">${getTime()}</div>
        </div>
    `;
    messageStream.appendChild(div);
    
    // Save to history
    if (!chatHistories[sessionPhone]) chatHistories[sessionPhone] = [];
    chatHistories[sessionPhone].push(div.cloneNode(true));
    
    scrollToBottom();
}


// Send Message Handler
async function sendMessage(textParam, interactiveReply = null) {
    const text = textParam || messageInput.value.trim();
    if (!text && !interactiveReply) return;
    
    appendUserMessage(text);
    messageInput.value = '';
    messageInput.focus();
    
    // Show typing instantly
    if (typingIndicator.parentNode) typingIndicator.parentNode.removeChild(typingIndicator);
    typingIndicator.style.display = 'flex';
    messageStream.appendChild(typingIndicator);
    scrollToBottom();

    try {
        const response = await fetch('/api/chat', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json'
            },
            body: JSON.stringify({
                message: text,
                sessionPhone: sessionPhone,
                interactiveReply: interactiveReply
            })
        });
        
        const data = await response.json();
        
        // Hide typing when response arrives
        typingIndicator.style.display = 'none';
        
        if (data.responses && data.responses.length > 0) {
            data.responses.forEach(payload => {
                appendBotMessage(payload);
            });
        }
    } catch (err) {
        console.error("Chat API error:", err);
        typingIndicator.style.display = 'none';
        appendBotMessage({ type: "text", text: { body: "_Connection to server failed. Please try again._" } });
    }
}

// Event Listeners
sendBtn.addEventListener('click', () => sendMessage());
messageInput.addEventListener('keypress', (e) => {
    if (e.key === 'Enter') {
        sendMessage();
    }
});

// Helper to create mock bubbles for hardcoded histories
function createMockBubble(sender, text) {
    const div = document.createElement('div');
    div.className = `message ${sender}`;
    if (sender === 'user') {
        div.innerHTML = `
            <div class="bubble">
                ${formatWhatsAppText(text)}
                <div class="timestamp">${getTime()} <i data-lucide="check-check"></i></div>
            </div>
        `;
    } else {
        div.innerHTML = `
            <div class="bubble">
                ${formatWhatsAppText(text)}
                <div class="timestamp">${getTime()}</div>
            </div>
        `;
    }
    return div;
}

// 1. Pre-care (Telugu) - Venkatesh (+911111111111)
chatHistories['+911111111111'] = [
    createMockBubble('user', 'namaskaram andi, naku ivf treatment gurinchi konni doubts unnayi'),
    createMockBubble('bot', 'Namaskaram! Meeku emi doubts unnayo adagandi. Nenu sahayam chesthanu.'),
    createMockBubble('user', 'treatment ki entha karchu avthundi?'),
    createMockBubble('bot', 'Treatment karchu mee samasya mariyu avasaramaina treatment type paina adharapaduntundi. Doctor gari tho consultation tarvata meeku exact ga cheppagalamu.')
];

// 2. Pre-care (Escalate) - Suresh (+912222222222)
chatHistories['+912222222222'] = [
    createMockBubble('user', 'I need more information about the treatments, but the answers are too generic.'),
    createMockBubble('bot', 'I understand you are looking for specific details. However, specific treatment information requires a consultation with our doctor.'),
    createMockBubble('user', 'This is not helpful. I want to talk to a human right now!'),
    createMockBubble('bot', 'I am transferring your chat to our support team. A human agent will connect with you shortly.')
];

// 3. Post-care (Escalate) - Ramesh (+913333333333)
chatHistories['+913333333333'] = [
    createMockBubble('bot', 'Hello Ramesh, how are you feeling today after your medication?'),
    createMockBubble('user', 'I am having severe side effects. My stomach is hurting a lot.'),
    createMockBubble('bot', 'I am sorry to hear that. Could you rate your pain on a scale of 1 to 10?'),
    createMockBubble('user', 'It is an 8. This is unacceptable. Put me through to the doctor immediately!'),
    createMockBubble('bot', 'I understand this is urgent. I am escalating this to our medical team. A doctor will reach out to you immediately.')
];

// 4. Post-care (Telugu) - Mahesh (+914444444444)
chatHistories['+914444444444'] = [
    createMockBubble('bot', 'Namaskaram Mahesh garu, ee roju mee health ela undi?'),
    createMockBubble('user', 'koncham better ga undi andi, kani inka kasta neerasam ga undi'),
    createMockBubble('bot', 'Neerasam ga undatam sahajame. Meeru saraina aharam tesukuntunnara?'),
    createMockBubble('user', 'ha tesukuntunnanu. repatiki taggutundi ani aashistunnanu.')
];
