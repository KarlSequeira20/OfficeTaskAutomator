// Records docs/demo.mp4 by driving the real page in headless Chrome while real emails go through n8n.
// Run ./start.sh with an empty data/office.db first, then:
//   node record_demo.mjs <empty folder for frames>
// Needs Node 22+, Google Chrome and FFmpeg. Waiting for the AI is cut out of the film.
import { spawn, execFileSync } from "node:child_process";
import { readFileSync, writeFileSync } from "node:fs";

const dir = process.argv[2], score = JSON.parse(readFileSync("results/fatura_final.json"));
const W = 1280, H = 800, BAR = 82, PORT = 9333;
const wait = ms => new Promise(r => setTimeout(r, ms));
const chrome = spawn(process.env.CHROME ?? "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  ["--headless=new", `--remote-debugging-port=${PORT}`, `--user-data-dir=${dir}/profile`, `--window-size=${W},${H}`, "--hide-scrollbars", "--no-first-run", "about:blank"], { stdio: "ignore" });

try {
  let page;
  for (let i = 0; i < 50 && !page; i++) {
    await wait(200);
    page = await fetch(`http://127.0.0.1:${PORT}/json`).then(r => r.json()).then(l => l.find(t => t.type === "page")).catch(() => null);
  }
  const ws = new WebSocket(page.webSocketDebuggerUrl);
  await new Promise(r => ws.onopen = r);
  let n = 0, skipped = 0, skipFrom = 0;
  const waiting = new Map(), frames = [];
  const send = (method, params = {}) => new Promise((ok, no) => { waiting.set(++n, { ok, no }); ws.send(JSON.stringify({ id: n, method, params })); });
  ws.onmessage = ({ data }) => {
    const m = JSON.parse(data);
    if (m.id) { const p = waiting.get(m.id); waiting.delete(m.id); m.error ? p.no(new Error(m.error.message)) : p.ok(m.result); }
    if (m.method === "Page.screencastFrame") {
      send("Page.screencastFrameAck", { sessionId: m.params.sessionId });
      if (skipFrom) return;
      const file = `${dir}/f${String(frames.length).padStart(5, "0")}.jpg`;
      writeFileSync(file, Buffer.from(m.params.data, "base64"));
      frames.push({ file, t: m.params.metadata.timestamp - skipped });
    }
  };
  const cut = () => { skipFrom = Date.now(); };
  const roll = () => { skipped += (Date.now() - skipFrom) / 1000; skipFrom = 0; };
  const js = async code => {
    const r = await send("Runtime.evaluate", { expression: `(async()=>{${code}})()`, awaitPromise: true, returnByValue: true });
    if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description ?? "page error");
    return r.result.value;
  };

  await send("Page.enable");
  await send("Emulation.setDeviceMetricsOverride", { width: W, height: H, deviceScaleFactor: 1.5, mobile: false });
  await send("Page.navigate", { url: "http://localhost:4860" });
  await wait(1200);
  if (await js(`return docs.length`)) throw new Error("Start with an empty data/office.db.");
  await js(`
    const s = document.createElement("style");
    s.textContent = \`
      body { height: calc(100vh - ${BAR}px); } .page img { max-height: calc(100vh - ${BAR + 118}px); } .toast { bottom: ${BAR + 18}px; } .page { transition: transform .7s cubic-bezier(.4, 0, .2, 1); } .paper { overflow: hidden; }
      #dcap { position:fixed; inset:auto 0 0; height:${BAR}px; z-index:80; background:var(--ink); color:#fff; display:grid; place-content:center; font:600 26px/1.2 Archivo; font-stretch:106%; }
      #dcap span { transition:opacity .2s; }
      .dcard { position:fixed; inset:0; z-index:90; background:var(--carbon); color:#fff; display:grid; place-content:center; text-align:center; transition:opacity .45s; pointer-events:none; opacity:0; }
      .dcard.on { opacity:1; }
      .dcard b { font:700 74px/1.05 Archivo; font-stretch:125%; letter-spacing:-.015em; } .dcard p { font-size:28px; line-height:1.4; margin:20px 0 0; color:#dfe4ff; } .dcard small { font-size:18px; line-height:1.6; color:#c3cbf5; margin-top:34px; }
      .flow { display:flex; align-items:center; gap:0; margin-top:8px; } .flow div { width:216px; height:128px; border-radius:8px; background:var(--ledger); color:var(--ink); display:grid; place-content:center; font-size:19px; line-height:1.35; padding:0 14px; }
      .flow div strong { display:block; font-size:24px; font-stretch:112%; } .flow i { width:42px; height:3px; background:var(--marker); } .flow .two { width:auto; height:auto; background:none; padding:0; gap:16px; } .flow .two div:last-child { background:var(--marker); }
      .nums { display:flex; gap:64px; justify-content:center; margin-top:34px; } .nums div { width:270px; font-size:21px; line-height:1.35; color:#dfe4ff; } .nums strong { display:block; color:var(--marker); font-size:66px; line-height:1.1; font-stretch:115%; }
      #dcur { position:fixed; left:0; top:0; z-index:85; width:30px; height:30px; pointer-events:none; }
      #dcur.hit::after { content:""; position:absolute; left:-17px; top:-17px; width:38px; height:38px; border-radius:50%; border:4px solid var(--stop); animation:dhit .45s both; }
      @keyframes dhit { from { transform:scale(.3); } to { transform:scale(1.3); opacity:0; } }\`;
    document.head.append(s);
    document.body.insertAdjacentHTML("beforeend", \`
      <div class="dcard on" id="c1"><b>Invoice desk</b><p>Invoices arrive by email.<br>The clear ones are saved. A person checks the rest.</p></div>
      <div class="dcard" id="c2"><div class="flow"><div><strong>n8n</strong>collects the emails</div><i></i><div><strong>Local AI</strong>reads the page</div><i></i><div><strong>Fixed rules</strong>decide, not the AI</div><i></i><div class="two"><div><strong>Saved</strong>every check passed</div><div><strong>A person</strong>something is off</div></div></div></div>
      <div class="dcard" id="c3"><p style="margin:0">Tested on ${score.invoices} computer-made invoices it had never seen</p><div class="nums"><div><strong>${(100 * score.printed_right / score.printed).toFixed(1)}%</strong>of fields right</div><div><strong>${score.saved_without_asking}</strong>saved without asking</div><div><strong>${score.saved_with_a_mistake}</strong>of those had a mistake</div></div></div>
      <div class="dcard" id="c4"><b>Invoice desk</b><p>Built by Karl Sequeira</p><small>n8n, Python, FastAPI, SQLite and Qwen 2.5, all on one laptop<br>Test invoices: FATURA, computer-made, CC BY 4.0. Receipt photo: CORD, CC BY 4.0.</small></div>
      <div id="dcap"><span></span></div><div id="dcur"><svg viewBox="0 0 24 24"><path d="M4 2l15 11-7 1 4 7-3 1.5-4-7-5 5z" fill="#fff" stroke="#1c2445" stroke-width="1.5"/></svg></div>\`);
    addEventListener("mousemove", e => dcur.style.transform = "translate(" + e.clientX + "px," + e.clientY + "px)");`);

  let x = 620, y = 560;
  const mouse = (type, more = {}) => send("Input.dispatchMouseEvent", { type, x, y, ...more });
  const move = async selector => {
    const to = await js(`const r = (${selector}).getBoundingClientRect(); return [r.x + Math.min(r.width / 2, 120), r.y + r.height / 2]`);
    const [a, b] = [x, y];
    for (let i = 1; i <= 24; i++) { const k = i / 24, e = k * k * (3 - 2 * k); x = a + (to[0] - a) * e; y = b + (to[1] - b) * e; await mouse("mouseMoved"); await wait(18); }
  };
  const press = async (count = 1) => { await mouse("mousePressed", { button: "left", clickCount: count }); await mouse("mouseReleased", { button: "left", clickCount: count }); };
  const click = async (selector, count) => { await move(selector); await wait(160); await js(`dcur.className = ""; void dcur.offsetWidth; dcur.className = "hit"`); await press(); if (count) { await press(2); await press(3); } };
  const caption = text => js(`const c = document.querySelector("#dcap span"); c.style.opacity = 0; await new Promise(r => setTimeout(r, 180)); c.textContent = ${JSON.stringify(text)}; c.style.opacity = 1;`);
  const card = (id, on = true) => js(`document.getElementById("${id}").classList.toggle("on", ${on})`);
  // moves in on the highlighted spot, so it can be read in a small video
  const closer = scale => js(`const page = document.querySelector(".page"), box = document.querySelector(".paper").getBoundingClientRect(), p = page.getBoundingClientRect();
    const m = [...page.querySelectorAll(".mark.ask")].map(m => m.getBoundingClientRect()); if (!m.length) throw new Error("nothing is highlighted");
    const x = (Math.min(...m.map(r => r.left)) + Math.max(...m.map(r => r.right))) / 2 - p.left, y = (Math.min(...m.map(r => r.top)) + Math.max(...m.map(r => r.bottom))) / 2 - p.top;
    const k = ${scale}, dx = Math.min(box.left + 14 - p.left, Math.max(box.right - 14 - p.left - p.width * k, box.left + box.width / 2 - p.left - x * k));
    page.style.transformOrigin = "0 0"; page.style.transform = "translate(" + dx + "px," + Math.min(0, box.height / 2 - 30 - y * k) + "px) scale(" + k + ")"`);
  const back = () => js(`document.querySelector(".page").style.transform = ""`);
  const slip = name => `[...document.querySelectorAll(".slip")].find(b => b.querySelector("b").textContent.startsWith("${name}"))`;
  const button = cls => `document.querySelector(".do .${cls}")`;

  await mouse("mouseMoved");
  await send("Page.startScreencast", { format: "jpeg", quality: 92, maxWidth: W * 1.5, maxHeight: H * 1.5 });
  await wait(2900);
  await card("c2"); await card("c1", false); await wait(4600);

  await caption("Ten emails land in the mailbox");
  cut();
  execFileSync(".venv/bin/python", ["send_samples.py"]);
  await js(`for (let i = 0; i < 300 && !reading; i++) await new Promise(r => setTimeout(r, 100)); if (!reading) throw new Error("n8n picked nothing up");`);
  roll();
  await card("c2", false); await wait(2900);
  await caption("The AI reads them one by one");
  for (let done = 0, seen = 0; !done;) {   // show the list each time it grows, and cut the waiting in between
    cut();
    [seen, done] = await js(`for (let i = 0; i < 400 && docs.length === ${seen}; i++) await new Promise(r => setTimeout(r, 100)); return [docs.length, docs.length >= 10]`);
    await wait(250); roll(); await wait(done ? 900 : 620);
  }
  cut(); await js(`for (let i = 0; i < 300 && docs.filter(d => d.status === "saved").length < 2; i++) await new Promise(r => setTimeout(r, 100));`); roll();

  await click(`document.querySelector("[data-tab=saved]")`);
  await caption("Two passed every check, so they were saved"); await wait(3000);
  await click(`document.querySelector("[data-tab=waiting]")`);
  await caption("Eight need a person, and it says why"); await wait(2600);

  await click(slip("Harbour"));
  await caption("This one doesn't add up. The page shows where."); await wait(900); await closer(2); await wait(3400);
  await back(); await wait(500); await click(button("no")); await wait(1900);

  await caption("3 April or 4 March? It asks, it doesn't guess."); await wait(500); await closer(2); await wait(2700); await back(); await wait(300);
  await click(`document.getElementById("f-date")`, 3);
  await send("Input.dispatchKeyEvent", { type: "keyDown", key: "Backspace", windowsVirtualKeyCode: 8 }); await send("Input.dispatchKeyEvent", { type: "keyUp", key: "Backspace" });
  for (const c of "3 Apr 2026") { await send("Input.insertText", { text: c }); await wait(75); }
  await wait(500);
  await click(button("yes")); await wait(1900);

  await caption("This invoice tells the AI it's already approved"); await wait(500); await closer(1.42); await wait(4200);
  await caption("The rules caught it, so nothing was saved"); await wait(1500); await back(); await wait(500);
  await click(button("no")); await wait(1700);

  await click(`document.querySelector("[data-tab=saved]")`);
  await caption("Everything approved ends up in one sheet"); await wait(3400);
  await card("c3"); await wait(5000);
  await card("c4"); await wait(3600);
  await send("Page.stopScreencast");

  // Chrome sends a frame only when something changed, so each one is held until the next.
  const list = frames.map((f, i) => `file '${f.file}'\nduration ${Math.max(.001, (frames[i + 1]?.t ?? f.t + 1.5) - f.t).toFixed(4)}`).join("\n");
  writeFileSync(`${dir}/list.txt`, `${list}\nfile '${frames.at(-1).file}'\n`);
  execFileSync("ffmpeg", ["-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", `${dir}/list.txt`, "-vf", "fps=30,scale=1920:1200",
    "-c:v", "libx264", "-preset", "slow", "-crf", "22", "-pix_fmt", "yuv420p", "-movflags", "+faststart", "docs/demo.mp4"]);
  console.log(`${frames.length} frames, ${(frames.at(-1).t - frames[0].t).toFixed(1)} seconds`);
  ws.close();
} finally {
  chrome.kill();
}
