(() => {
  const statePill = document.getElementById("state-pill");
  const enableBtn = document.getElementById("enable-jarvis-btn");
  const installPwaBtn = document.getElementById("install-pwa-btn");
  const chatStream = document.getElementById("chat-stream");
  const lastUserEl = document.getElementById("last-user");
  const lastReplyEl = document.getElementById("last-reply");
  const textInput = document.getElementById("text-input");
  const sendBtn = document.getElementById("send-btn");
  const micBtn = document.getElementById("mic-btn");
  const stopTtsBtn = document.getElementById("stop-tts-btn");
  const muteBtn = document.getElementById("mute-btn");
  const clearChatBtn = document.getElementById("clear-chat-btn");
  const hudCaption = document.getElementById("hud-caption");

  // Local persistence keys
  const CHAT_KEY = "jarvis_web_chat_v1";
  const MEM_KEY = "jarvis_web_memories_v1";
  const TASK_KEY = "jarvis_web_tasks_v1";
  const CFG_KEY = "jarvis_web_cfg_v1";

  let config = {
    model: "openai/gpt-oss-20b",
    speed: 1.0,
    volume: 0.9,
    muted: false,
    ...(JSON.parse(localStorage.getItem(CFG_KEY) || "{}")),
  };

  let chatHistory = JSON.parse(localStorage.getItem(CHAT_KEY) || "[]");
  let memories = JSON.parse(localStorage.getItem(MEM_KEY) || "[]");
  let tasks = JSON.parse(localStorage.getItem(TASK_KEY) || "[]");

  // Manual Enable JARVIS state (starts OFF; "Jarvis shutdown" turns it OFF)
  let jarvisEnabled = false;
  let currentState = "SYSTEM ONLINE";
  let isSpeaking = false;
  let isListening = false;
  let deferredPrompt = null;
  let recognition = null;

  // Register Service Worker for Mobile PWA install
  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
  }

  window.addEventListener("beforeinstallprompt", (e) => {
    e.preventDefault();
    deferredPrompt = e;
    installPwaBtn.classList.remove("hidden");
  });

  installPwaBtn.addEventListener("click", async () => {
    if (!deferredPrompt) return;
    deferredPrompt.prompt();
    await deferredPrompt.userChoice;
    deferredPrompt = null;
    installPwaBtn.classList.add("hidden");
  });

  // Mobile Tab Switching
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".panel").forEach((p) => p.classList.remove("active-panel"));
      btn.classList.add("active");
      const target = document.getElementById(`panel-${btn.dataset.tab}`);
      if (target) target.classList.add("active-panel");
    });
  });

  // Clock
  const clockEl = document.getElementById("clock-display");
  const dateEl = document.getElementById("date-display");
  function updateClock() {
    const now = new Date();
    clockEl.textContent = now.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
    dateEl.textContent = now.toLocaleDateString([], { weekday: "long", month: "short", day: "numeric", year: "numeric" });
  }
  setInterval(updateClock, 1000);
  updateClock();

  // Animated 60fps Canvas Visualizer
  const canvas = document.getElementById("jarvis-canvas");
  const ctx = canvas.getContext("2d");
  let phase = 0;
  let audioEnergy = 0;

  function drawVisualizer() {
    const w = canvas.width;
    const h = canvas.height;
    const cx = w / 2;
    const cy = h / 2;
    const maxR = Math.min(w, h) * 0.42;

    ctx.clearRect(0, 0, w, h);

    const speed =
      currentState === "THINKING" ? 2.4 :
      currentState === "SPEAKING" ? 1.8 :
      currentState === "LISTENING" ? 1.5 : 0.9;
    phase += 0.03 * speed;

    if (currentState === "SPEAKING" || currentState === "LISTENING") {
      audioEnergy = 0.45 + 0.45 * Math.abs(Math.sin(phase * 3.1));
    } else if (currentState === "THINKING") {
      audioEnergy = 0.35 + 0.25 * Math.sin(phase * 2.5);
    } else {
      audioEnergy *= 0.9;
    }

    const color =
      currentState === "ERROR" ? "#ff5370" :
      currentState === "LISTENING" ? "#00ffc8" :
      currentState === "THINKING" ? "#7c4dff" : "#00e5ff";

    // Outer glow
    const grad = ctx.createRadialGradient(cx, cy, maxR * 0.2, cx, cy, maxR * 1.15);
    grad.addColorStop(0, "rgba(0, 229, 255, 0.25)");
    grad.addColorStop(1, "rgba(0, 0, 0, 0)");
    ctx.fillStyle = grad;
    ctx.beginPath();
    ctx.arc(cx, cy, maxR * 1.15, 0, Math.PI * 2);
    ctx.fill();

    // Rotating segmented outer ring
    ctx.strokeStyle = color;
    ctx.lineWidth = 3;
    for (let i = 0; i < 3; i++) {
      const start = phase + (i * Math.PI * 2) / 3;
      ctx.beginPath();
      ctx.arc(cx, cy, maxR * 0.92, start, start + 1.2);
      ctx.stroke();
    }

    // Counter-rotating ring
    ctx.strokeStyle = "#38bdf8";
    ctx.lineWidth = 3.5;
    for (let i = 0; i < 4; i++) {
      const start = -phase * 1.3 + (i * Math.PI) / 2;
      ctx.beginPath();
      ctx.arc(cx, cy, maxR * 0.78, start, start + 0.85);
      ctx.stroke();
    }

    // Radial waveform bars
    const bars = 40;
    ctx.strokeStyle = color;
    ctx.lineWidth = 2.5;
    for (let i = 0; i < bars; i++) {
      const angle = (i / bars) * Math.PI * 2 + phase * 0.4;
      const wave = Math.abs(Math.sin(i * 0.7 + phase * 4));
      const len = 4 + audioEnergy * 24 * wave;
      const r1 = maxR * 0.56;
      const r2 = Math.min(maxR * 0.74, r1 + len);
      ctx.beginPath();
      ctx.moveTo(cx + Math.cos(angle) * r1, cy + Math.sin(angle) * r1);
      ctx.lineTo(cx + Math.cos(angle) * r2, cy + Math.sin(angle) * r2);
      ctx.stroke();
    }

    // Core orb
    ctx.fillStyle = "rgba(6, 15, 32, 0.92)";
    ctx.strokeStyle = color;
    ctx.lineWidth = 2.5;
    ctx.beginPath();
    ctx.arc(cx, cy, maxR * 0.46, 0, Math.PI * 2);
    ctx.fill();
    ctx.stroke();

    ctx.fillStyle = "#f0faff";
    ctx.font = "bold 18px Segoe UI, sans-serif";
    ctx.textAlign = "center";
    ctx.fillText("J.A.R.V.I.S", cx, cy + 2);

    ctx.fillStyle = color;
    ctx.font = "bold 10px Consolas, monospace";
    ctx.fillText(currentState, cx, cy + 20);

    requestAnimationFrame(drawVisualizer);
  }
  drawVisualizer();

  function setState(state, caption) {
    currentState = state;
    statePill.textContent = state;
    if (caption) hudCaption.textContent = caption;
  }

  // Render lists
  function renderChat() {
    chatStream.innerHTML = "";
    for (const msg of chatHistory) {
      const div = document.createElement("div");
      div.className = `msg-card ${msg.role === "user" ? "msg-user" : "msg-bot"}`;
      const meta = document.createElement("div");
      meta.className = "msg-meta";
      meta.textContent = msg.role === "user" ? "YOU" : "J.A.R.V.I.S";
      const body = document.createElement("div");
      body.textContent = msg.content;
      div.appendChild(meta);
      div.appendChild(body);
      chatStream.appendChild(div);
    }
    chatStream.scrollTop = chatStream.scrollHeight;
  }

  function appendMessage(role, content) {
    chatHistory.push({ role, content });
    if (chatHistory.length > 60) chatHistory = chatHistory.slice(-60);
    localStorage.setItem(CHAT_KEY, JSON.stringify(chatHistory));
    renderChat();
    if (role === "user") lastUserEl.textContent = `You: ${content}`;
    else lastReplyEl.textContent = `JARVIS: ${content}`;
  }

  function renderTasks() {
    const list = document.getElementById("task-list");
    list.innerHTML = "";
    tasks.forEach((t, idx) => {
      const li = document.createElement("li");
      li.textContent = t;
      const del = document.createElement("button");
      del.className = "item-del";
      del.textContent = "✕";
      del.onclick = () => {
        tasks.splice(idx, 1);
        localStorage.setItem(TASK_KEY, JSON.stringify(tasks));
        renderTasks();
      };
      li.appendChild(del);
      list.appendChild(li);
    });
  }

  function renderMemories() {
    const list = document.getElementById("memory-list");
    list.innerHTML = "";
    memories.forEach((m, idx) => {
      const li = document.createElement("li");
      li.textContent = m;
      const del = document.createElement("button");
      del.className = "item-del";
      del.textContent = "✕";
      del.onclick = () => {
        memories.splice(idx, 1);
        localStorage.setItem(MEM_KEY, JSON.stringify(memories));
        renderMemories();
      };
      li.appendChild(del);
      list.appendChild(li);
    });
  }

  // Speech Synthesis
  function stopSpeaking() {
    if ("speechSynthesis" in window) window.speechSynthesis.cancel();
    isSpeaking = false;
    stopTtsBtn.disabled = true;
    setState(jarvisEnabled ? "LISTENING" : "IDLE");
  }

  function speak(text) {
    if (!text || config.muted || !("speechSynthesis" in window)) {
      if (jarvisEnabled) ensureBackgroundListening();
      return;
    }
    const clean = text.replace(/https?:\/\/\S+/g, "").replace(/[*_`#]/g, "").trim();
    if (!clean) return;
    window.speechSynthesis.cancel();
    const utter = new SpeechSynthesisUtterance(clean);
    utter.rate = Number(config.speed || 1.0);
    utter.volume = Number(config.volume ?? 0.9);
    utter.onstart = () => {
      isSpeaking = true;
      stopTtsBtn.disabled = false;
      setState("SPEAKING", "Speaking...");
    };
    utter.onend = () => {
      isSpeaking = false;
      stopTtsBtn.disabled = true;
      setState(jarvisEnabled ? "LISTENING" : "IDLE");
      if (jarvisEnabled) ensureBackgroundListening();
    };
    window.speechSynthesis.speak(utter);
  }

  // Safe arithmetic helper
  function safeEvalMath(expr) {
    const cleaned = expr.replace(/[^0-9+\-*/().%\s]/g, "").trim();
    if (!cleaned) return null;
    const fn = new Function(`"use strict"; return (${cleaned});`);
    const val = fn();
    return typeof val === "number" && Number.isFinite(val) ? val : null;
  }

  // Local Web/Mobile Command Router
  async function tryLocalCommand(rawText) {
    const raw = rawText.trim();
    const text = raw.replace(/^(?:(?:hey|hi|ok|okay)\s+)?jarvis[\s,:\-!]*/i, "").trim();
    const low = text.toLowerCase().replace(/[.!?]+$/, "").trim();

    if (/^(?:(?:hey|hi|ok|okay)\s+)?jarvis$/i.test(raw.replace(/[.!?]+$/, ""))) {
      return "Yes, I'm listening.";
    }
    if (/^(?:jarvis\s+)?(?:shutdown|shut down|deactivate)$/i.test(raw.replace(/[.!?]+$/, "")) || low === "shutdown") {
      setJarvisEnabled(false);
      return "Shutting down background mode. Click Enable JARVIS whenever you need me.";
    }
    if (low === "stop" || low === "stop speaking") {
      stopSpeaking();
      return "Stopped.";
    }
    if (low.includes("time is it") || low === "time") {
      return `The current time is ${new Date().toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}.`;
    }
    if (low.includes("today's date") || low === "date" || low === "what day is today") {
      return `Today is ${new Date().toLocaleDateString([], { weekday: "long", month: "long", day: "numeric", year: "numeric" })}.`;
    }
    if (low.startsWith("remember ")) {
      const fact = text.replace(/^remember\s+(?:that\s+)?/i, "").trim();
      if (fact) {
        memories.unshift(fact);
        localStorage.setItem(MEM_KEY, JSON.stringify(memories));
        renderMemories();
        return "Saved to memory.";
      }
    }
    const shopMatch = text.match(/^add\s+(.+?)\s+to\s+(?:my\s+)?(?:shopping|task)\s+list$/i);
    if (shopMatch) {
      tasks.unshift(shopMatch[1].trim());
      localStorage.setItem(TASK_KEY, JSON.stringify(tasks));
      renderTasks();
      return `Added ${shopMatch[1].trim()} to your list.`;
    }
    if (low.includes("weather")) {
      const cityMatch = low.match(/weather\s+(?:in|for)\s+(.+)$/);
      const city = cityMatch ? cityMatch[1].trim() : "";
      const res = await fetch(`/api/search?mode=weather&q=${encodeURIComponent(city)}`);
      const data = await res.json();
      return data.reply || data.error || "Weather unavailable.";
    }
    const ytPlay = text.match(/^(?:open\s+youtube\s+(?:and\s+)?)?play\s+(.+?)\s+(?:on|from|in)\s+youtube$/i);
    if (ytPlay) {
      const q = ytPlay[1].trim();
      const res = await fetch(`/api/search?mode=youtube&q=${encodeURIComponent(q)}`);
      const data = await res.json();
      if (data.url) window.open(data.url, "_blank", "noopener");
      return data.reply || `Playing ${q} on YouTube.`;
    }
    const sites = {
      google: "https://www.google.com",
      youtube: "https://www.youtube.com",
      gmail: "https://mail.google.com",
      github: "https://github.com",
      linkedin: "https://www.linkedin.com",
      chatgpt: "https://chatgpt.com",
      amazon: "https://www.amazon.in",
      netflix: "https://www.netflix.com",
      whatsapp: "https://wa.me/",
    };
    const openMatch = low.match(/^open\s+(.+)$/);
    if (openMatch && sites[openMatch[1].trim()]) {
      const name = openMatch[1].trim();
      window.open(sites[name], "_blank", "noopener");
      return `Opening ${name}.`;
    }
    const searchGoogle = text.match(/^(?:open\s+google\s+(?:and\s+)?)?search\s+(?:google\s+)?(?:for\s+)?(.+)$/i);
    if (searchGoogle) {
      const q = searchGoogle[1].trim();
      window.open(`https://www.google.com/search?q=${encodeURIComponent(q)}`, "_blank", "noopener");
      return `Searching Google for ${q}.`;
    }
    const calcMatch = text.match(/^(?:calculate|compute)\s+(.+)$/i);
    if (calcMatch) {
      const val = safeEvalMath(calcMatch[1]);
      if (val !== null) return `${calcMatch[1]} equals ${val}.`;
    }
    if (low === "tell me a joke") {
      return "Why do programmers prefer dark mode? Because light attracts bugs.";
    }
    return null;
  }

  async function processPrompt(rawText) {
    const clean = (rawText || "").trim();
    if (!clean) return;
    appendMessage("user", clean);
    setState("PROCESSING", "Processing...");

    try {
      const localReply = await tryLocalCommand(clean);
      if (localReply) {
        appendMessage("assistant", localReply);
        speak(localReply);
        return;
      }

      setState("THINKING", "Thinking...");
      const headers = { "Content-Type": "application/json" };
      const sessionKey = sessionStorage.getItem("jarvis_session_groq_key") || "";
      if (sessionKey) headers["X-Groq-Key"] = sessionKey;

      const resp = await fetch("/api/chat", {
        method: "POST",
        headers,
        body: JSON.stringify({
          model: config.model,
          messages: chatHistory.slice(-14),
          memories,
        }),
      });
      const data = await resp.json();
      if (!resp.ok) {
        const err = data.error || "AI request failed.";
        setState("ERROR", err);
        appendMessage("assistant", err);
        return;
      }
      appendMessage("assistant", data.reply);
      speak(data.reply);
    } catch (err) {
      const msg = `Network error: ${err.message}`;
      setState("ERROR", msg);
      appendMessage("assistant", msg);
    }
  }

  // Web Speech Recognition ("Hey Jarvis" wake word when Enable JARVIS is ON)
  const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;

  function ensureBackgroundListening() {
    if (!jarvisEnabled || !SpeechRec || isListening || isSpeaking || config.muted) return;
    startRecognition(true);
  }

  function startRecognition(wakeMode = false) {
    if (!SpeechRec) {
      appendMessage("assistant", "Voice recognition is not supported in this browser. Use text input or Chrome/Edge.");
      return;
    }
    if (isListening) return;
    recognition = new SpeechRec();
    recognition.lang = "en-US";
    recognition.interimResults = false;
    recognition.continuous = false;

    isListening = true;
    micBtn.textContent = "Listening...";
    setState("LISTENING", wakeMode ? "Listening for 'Hey Jarvis'..." : "Speak now...");

    recognition.onresult = (event) => {
      const transcript = event.results[0][0].transcript.trim();
      isListening = false;
      micBtn.textContent = "🎙 Listen";
      if (!transcript) return;

      if (wakeMode && jarvisEnabled) {
        const match = transcript.match(/\b(?:hey|hi|ok|okay)?\s*jarvis\b[,:\s]*(.*)/i);
        if (!match) {
          ensureBackgroundListening();
          return;
        }
        const cmd = (match[1] || "").trim();
        processPrompt(cmd || "Hey Jarvis");
      } else {
        processPrompt(transcript);
      }
    };

    recognition.onerror = () => {
      isListening = false;
      micBtn.textContent = "🎙 Listen";
      if (jarvisEnabled && !isSpeaking) {
        setTimeout(ensureBackgroundListening, 500);
      } else {
        setState("IDLE");
      }
    };

    recognition.onend = () => {
      isListening = false;
      micBtn.textContent = "🎙 Listen";
      if (jarvisEnabled && !isSpeaking) {
        setTimeout(ensureBackgroundListening, 350);
      }
    };

    try {
      recognition.start();
    } catch {
      isListening = false;
    }
  }

  function setJarvisEnabled(enabled) {
    jarvisEnabled = Boolean(enabled);
    enableBtn.classList.toggle("active", jarvisEnabled);
    enableBtn.setAttribute("aria-pressed", String(jarvisEnabled));
    enableBtn.textContent = jarvisEnabled ? "JARVIS Enabled: ON" : "Enable JARVIS: OFF";
    if (jarvisEnabled) {
      setState("LISTENING", "Background 'Hey Jarvis' active");
      ensureBackgroundListening();
    } else {
      if (recognition && isListening) recognition.stop();
      setState("IDLE", "Standby — Click Enable JARVIS to start");
    }
  }

  // Event bindings
  enableBtn.addEventListener("click", () => setJarvisEnabled(!jarvisEnabled));
  canvas.addEventListener("click", () => startRecognition(false));
  micBtn.addEventListener("click", () => startRecognition(false));
  stopTtsBtn.addEventListener("click", stopSpeaking);

  sendBtn.addEventListener("click", () => {
    const val = textInput.value.trim();
    if (!val) return;
    textInput.value = "";
    processPrompt(val);
  });
  textInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter") sendBtn.click();
  });

  muteBtn.addEventListener("click", () => {
    config.muted = !config.muted;
    muteBtn.textContent = config.muted ? "Unmute" : "Mute";
    if (config.muted) stopSpeaking();
    localStorage.setItem(CFG_KEY, JSON.stringify(config));
  });

  clearChatBtn.addEventListener("click", () => {
    chatHistory = [];
    localStorage.removeItem(CHAT_KEY);
    renderChat();
  });

  document.querySelectorAll(".chip").forEach((chip) => {
    chip.addEventListener("click", () => processPrompt(chip.dataset.cmd));
  });

  document.getElementById("add-task-btn").addEventListener("click", () => {
    const inp = document.getElementById("task-input");
    if (!inp.value.trim()) return;
    tasks.unshift(inp.value.trim());
    inp.value = "";
    localStorage.setItem(TASK_KEY, JSON.stringify(tasks));
    renderTasks();
  });

  document.getElementById("add-memory-btn").addEventListener("click", () => {
    const inp = document.getElementById("memory-input");
    if (!inp.value.trim()) return;
    memories.unshift(inp.value.trim());
    inp.value = "";
    localStorage.setItem(MEM_KEY, JSON.stringify(memories));
    renderMemories();
  });

  // Settings Modal
  const modal = document.getElementById("settings-modal");
  const speedInp = document.getElementById("cfg-speed");
  const volInp = document.getElementById("cfg-vol");

  document.getElementById("open-settings-btn").addEventListener("click", () => {
    document.getElementById("cfg-model").value = config.model;
    document.getElementById("cfg-api-key").value = sessionStorage.getItem("jarvis_session_groq_key") || "";
    speedInp.value = config.speed;
    volInp.value = config.volume;
    document.getElementById("cfg-speed-val").textContent = `${config.speed}x`;
    document.getElementById("cfg-vol-val").textContent = `${Math.round(config.volume * 100)}%`;
    modal.classList.remove("hidden");
  });

  speedInp.addEventListener("input", () => {
    document.getElementById("cfg-speed-val").textContent = `${speedInp.value}x`;
  });
  volInp.addEventListener("input", () => {
    document.getElementById("cfg-vol-val").textContent = `${Math.round(volInp.value * 100)}%`;
  });

  document.getElementById("close-settings-btn").addEventListener("click", () => modal.classList.add("hidden"));
  document.getElementById("save-settings-btn").addEventListener("click", () => {
    config.model = document.getElementById("cfg-model").value.trim() || "openai/gpt-oss-20b";
    config.speed = Number(speedInp.value);
    config.volume = Number(volInp.value);
    const k = document.getElementById("cfg-api-key").value.trim();
    if (k) sessionStorage.setItem("jarvis_session_groq_key", k);
    else sessionStorage.removeItem("jarvis_session_groq_key");
    localStorage.setItem(CFG_KEY, JSON.stringify(config));
    modal.classList.add("hidden");
  });

  document.getElementById("clear-mem-btn").addEventListener("click", () => {
    memories = [];
    localStorage.removeItem(MEM_KEY);
    renderMemories();
  });

  renderChat();
  renderTasks();
  renderMemories();
  muteBtn.textContent = config.muted ? "Unmute" : "Mute";
})();
