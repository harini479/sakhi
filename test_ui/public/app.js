const chatArea = document.getElementById('chat-area');
const messageInput = document.getElementById('message-input');
const sendBtn = document.getElementById('send-btn');
const typingIndicator = document.getElementById('typing-indicator');

// Generate or load a random session phone number
let sessionPhone = sessionStorage.getItem('sakhi_session_phone');
if (!sessionPhone) {
    sessionPhone = "+91" + Math.floor(1000000000 + Math.random() * 9000000000);
    sessionStorage.setItem('sakhi_session_phone', sessionPhone);
}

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
    
    html = html.replace(/\*(.*?)\*/g, '<span class="format-bold">$1</span>');
    html = html.replace(/_(.*?)_/g, '<span class="format-italic">$1</span>');
    html = html.replace(/```(.*?)```/g, '<span class="format-mono">$1</span>');
    
    // Auto-link URLs
    html = html.replace(/(https?:\/\/[^\s]+)/g, '<a href="$1" target="_blank" style="color: #027eb5;">$1</a>');
    
    return html;
}

// Scroll to bottom
function scrollToBottom() {
    chatArea.scrollTop = chatArea.scrollHeight;
}

// Render User Message
function appendUserMessage(text) {
    const div = document.createElement('div');
    div.className = 'message user';
    div.innerHTML = `
        <div class="bubble">
            ${formatWhatsAppText(text)}
            <div class="timestamp">${getTime()}</div>
        </div>
    `;
    chatArea.appendChild(div);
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
        
        // Render debug metadata if present (intent, route, mode)
        if (payload.metadata) {
            let badges = [];
            if (payload.metadata.mode) badges.push(`[Mode: ${payload.metadata.mode}]`);
            if (payload.metadata.intent) badges.push(`[Intent: ${payload.metadata.intent}]`);
            if (payload.metadata.route) badges.push(`[Route: ${payload.metadata.route}]`);
            
            if (badges.length > 0) {
                bubbleContent += `<div style="font-size: 10px; color: #888; margin-top: 6px; font-family: monospace;">${badges.join(" ")}</div>`;
            }
        }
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
            bubbleContent += formatWhatsAppText(interactive.body.text);
        }

        if (interactive.type === 'list' && interactive.action?.sections) {
            bubbleContent += `<div class="interactive-list">`;
            
            interactive.action.sections.forEach(section => {
                if (section.title) {
                    bubbleContent += `<div style="font-size: 12px; color: #888; margin-top: 8px; margin-bottom: 4px; text-transform: uppercase;">${section.title}</div>`;
                }
                
                section.rows.forEach(row => {
                    bubbleContent += `
                        <button class="list-btn" onclick="sendInteractiveReply('${row.id}', '${row.title.replace(/'/g, "\\'")}', '${(row.description || '').replace(/'/g, "\\'")}')">
                            <div class="list-title">${row.title}</div>
                            ${row.description ? `<div class="list-desc">${row.description}</div>` : ''}
                        </button>
                    `;
                });
            });
            
            bubbleContent += `</div>`;
        } else if (interactive.type === 'button' && interactive.action?.buttons) {
            bubbleContent += `<div class="interactive-buttons" style="margin-top: 10px; display: flex; flex-direction: column; gap: 8px;">`;
            interactive.action.buttons.forEach(btn => {
                if (btn.type === 'reply') {
                    bubbleContent += `
                        <button class="list-btn" style="text-align: center; color: #027eb5; font-weight: bold; background: #f0f0f0; border: 1px solid #ccc; padding: 8px; border-radius: 8px;" onclick="sendInteractiveReply('${btn.reply.id}', '${btn.reply.title.replace(/'/g, "\\'")}', '')">
                            ${btn.reply.title}
                        </button>
                    `;
                }
            });
            bubbleContent += `</div>`;
        } else if (interactive.type === 'cta_url' && interactive.action?.parameters) {
            const params = interactive.action.parameters;
            bubbleContent += `
                <div style="margin-top: 10px;">
                    <a href="${params.url}" target="_blank" style="display: block; text-align: center; background-color: #027eb5; color: white; padding: 10px; border-radius: 8px; text-decoration: none; font-weight: bold; font-family: sans-serif;">
                        ${params.display_text}
                    </a>
                </div>
            `;
        }
    }

    div.innerHTML = `
        <div class="bubble">
            ${bubbleContent}
            <div class="timestamp">${getTime()}</div>
        </div>
    `;
    
    // Append to chat area
    chatArea.appendChild(div);
    scrollToBottom();
}

// Send Message API Call
async function sendMessageAPI(messageText, interactiveReply = null) {
    typingIndicator.style.display = 'flex';
    scrollToBottom();

    try {
        const response = await fetch('/api/chat', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                message: messageText,
                sessionPhone: sessionPhone,
                interactiveReply: interactiveReply
            })
        });

        const data = await response.json();
        typingIndicator.style.display = 'none';

        if (data.responses && data.responses.length > 0) {
            // Render each message part with a slight delay for realism
            for (let i = 0; i < data.responses.length; i++) {
                setTimeout(() => {
                    appendBotMessage(data.responses[i]);
                }, i * 500); // 500ms delay between parts
            }
        }
    } catch (error) {
        typingIndicator.style.display = 'none';
        appendBotMessage({ type: 'text', text: { body: "⚠️ Connection error to test server." }});
        console.error("API Error:", error);
    }
}

// User sends text
function handleSend() {
    const text = messageInput.value.trim();
    if (!text) return;
    
    appendUserMessage(text);
    messageInput.value = '';
    
    sendMessageAPI(text, null);
}

// User clicks a list item
window.sendInteractiveReply = function(id, title, description) {
    appendUserMessage(title); // Show what they clicked
    
    const interactiveReply = {
        type: 'list_reply',
        id: id,
        title: title,
        description: description
    };

    sendMessageAPI("", interactiveReply);
};

// Event Listeners
sendBtn.addEventListener('click', handleSend);
messageInput.addEventListener('keypress', (e) => {
    if (e.key === 'Enter') handleSend();
});
