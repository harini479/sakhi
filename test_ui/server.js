const express = require("express");
const path = require("path");
require("dotenv").config({ path: path.join(__dirname, "../.env") });

const { handleWebChat } = require("./webChatHandler");

const app = express();
const PORT = 3001; // Run on a separate port from the main app

app.use(express.json());

// Serve the static web UI
app.use(express.static(path.join(__dirname, "public")));

// API endpoint for the web chat
app.post("/api/chat", handleWebChat);

app.listen(PORT, () => {
  console.log(`🧪 Test UI Server running at http://localhost:${PORT}`);
});
