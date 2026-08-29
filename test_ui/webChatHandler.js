const axios = require("axios");
const { EventSource } = require("eventsource");


// ==========================================
// CONFIGURATION & CONSTANTS
// ==========================================
const BACKEND_API_URL = process.env.BACKEND_API_URL || "http://localhost:8000";
const SUPPORT_API_TIMEOUT_MS = Number(process.env.SAKHI_API_TIMEOUT_MS) || 60000;

// Helper to normalize phone
function normalisePhoneNumberForApi(raw) {
  if (!raw) return null;
  return raw.startsWith("+") ? raw : `+${raw}`;
}

exports.handleWebChat = async (req, res) => {
  const { message, sessionPhone, interactiveReply } = req.body;
  const phoneNumber = normalisePhoneNumberForApi(sessionPhone);
  
  // We will accumulate responses for the UI
  const responses = [];
  
  // Helper to push to our local array instead of whatsapp api
  const sendMockMessage = async (payload) => {
      // payload could be a string or object.
      // We normalize it slightly to match the expected format on frontend
      if (typeof payload === "string") {
          responses.push({ type: "text", text: { body: payload } });
      } else {
          responses.push(payload);
      }
  };

  try {
    // 0. Hospital Workflow Step Check
    // If it's a booking flow action or an active session input, we hit the workflow API
    const workflowResp = await axios.post(`${BACKEND_API_URL}/api/workflow_step`, {
        phone: phoneNumber,
        reply_id: interactiveReply ? interactiveReply.id : "",
        text: message || ""
    });
    
    if (workflowResp.data && workflowResp.data.handled) {
        if (workflowResp.data.message) {
            await sendMockMessage(workflowResp.data.message);
        }
        return res.json({ responses });
    }

    // 1. Hospital detail tap: Test UI uses python helper endpoint
    // hospital_message_builder.py generates IDs like "hospital_<placeId>"
    if (interactiveReply && interactiveReply.id && interactiveReply.id.startsWith("hospital_")) {
      const placeId = interactiveReply.id.replace("hospital_", "");
      const resp = await axios.get(`${BACKEND_API_URL}/api/hospital_details?place_id=${placeId}`);
      await sendMockMessage(resp.data.message);
      return res.json({ responses });
    }

    // 2. Proxy request to FastAPI backend
    const payload = {
      user_id: null,
      phone_number: phoneNumber,
      message: message || "", // interactive replies (like follow-ups) can be empty
      language: "en", // Backend detects language internally
    };

    // If it's an interactive reply (like clicking a follow-up button from the backend)
    // We send the title as the message to the backend
    // BUT skip hospital list taps—they are handled above, not sent to /sakhi/chat
    if (interactiveReply && interactiveReply.title) {
        payload.message = interactiveReply.title;
    }

    const enqueueResp = await axios.post(`${BACKEND_API_URL}/sakhi/chat`, payload, {
      headers: { "Content-Type": "application/json" },
      timeout: SUPPORT_API_TIMEOUT_MS,
      validateStatus: (status) => status >= 200 && status < 500,
    });

    if (enqueueResp.status >= 400) {
      console.error("Backend API error", enqueueResp.data);
      await sendMockMessage("Sorry, the backend is unavailable right now.");
      return res.json({ responses });
    }

    let data;
    if (enqueueResp.data.task_id) {
        const taskId = enqueueResp.data.task_id;
        data = await new Promise((resolve, reject) => {
            const eventSource = new EventSource(
                `${BACKEND_API_URL}/sakhi/chat/stream/${taskId}`
            );
            eventSource.onmessage = (event) => {
                eventSource.close();
                resolve(JSON.parse(event.data));
            };
            eventSource.onerror = () => {
                eventSource.close();
                reject(new Error("SSE connection failed"));
            };
            // Timeout after 30s
            setTimeout(() => {
                eventSource.close();
                reject(new Error("SSE timeout"));
            }, 30000);
        });
    } else {
        data = enqueueResp.data;
    }

    // 3. Render Backend Responses

    // Check if this is a hospital_search response — if so, we'll show the
    // interactive hospital list instead of the plain Google Maps link.
    const isHospitalSearch = (data.route === "hospital_search" && data.intent === "hospital search");

    // A. Main Text Reply (suppress when hospital list will be shown)
    if (data.reply && !isHospitalSearch) {
        // Build the base payload containing the text and metadata for UI rendering
        const msgPayload = {
            type: "text",
            text: { body: data.reply },
            metadata: {
                mode: data.mode,
                intent: data.intent,
                route: data.route
            }
        };
        await sendMockMessage(msgPayload);
    }

    // B. YouTube Link
    if (data.youtube_link) {
        await sendMockMessage({ type: "text", text: { body: data.youtube_link, preview_url: true } });
    }

    // C. Infographic
    if (data.infographic_url) {
        await sendMockMessage({ type: "image", image: { link: data.infographic_url } });
    }

    // D. Onboarding Complete Image
    // if (data.mode === "onboarding_complete" && data.image) {
    //     const introImageUrl = "https://sakhi-infographics.s3.ap-south-2.amazonaws.com/images/Sakhi_Intr.jpeg";
    //     await sendMockMessage({ type: "image", image: { link: introImageUrl } });
    // }

    // E. Hospital Search Interactive List (replaces the maps link)
    if (isHospitalSearch) {
        const zipcode = data.zip_code || (message && message.match(/\b\d{6}\b/) ? message.match(/\b\d{6}\b/)[0] : null);
        if (zipcode) {
            try {
                const resp = await axios.get(`${BACKEND_API_URL}/api/hospitals?zipcode=${zipcode}`);
                if (resp.data && resp.data.message) {
                    await sendMockMessage(resp.data.message);
                }
            } catch (err) {
                console.error("Failed to fetch hospitals from backend", err.message);
            }
        }
    }
    
    res.json({ responses });

  } catch (error) {
    console.error("Web Chat Error:", error.message);
    res.status(500).json({ error: "Internal server error" });
  }
};
