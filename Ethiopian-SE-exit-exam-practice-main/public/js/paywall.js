const TOKEN_KEY = "access_token";
const rawFetch = window.fetch.bind(window);
window.fetch = (url, opts = {}) => {
  const t = localStorage.getItem(TOKEN_KEY);
  return rawFetch(url, t ? { ...opts, headers: { ...opts.headers, "X-Access-Token": t } } : opts).then((res) => {
    if (t && res.status === 401 && localStorage.getItem(TOKEN_KEY) === t) {
      localStorage.removeItem(TOKEN_KEY);
      alert("አካውንትዎ በሌላ መሣሪያ ተከፍቷል። እንደገና ይግቡ።");
      location.reload();
    }
    return res;
  });
};
setInterval(() => localStorage.getItem(TOKEN_KEY) && fetch("/api/me"), 30000);

async function showPaywall() {
  if (document.getElementById("paywall")) return;
  const { status } = await (await fetch("/api/me")).json();
  const note = { pending: "⏳ ደረሰኝዎ እየተረጋገጠ ነው።", rejected: "❌ ደረሰኝዎ ውድቅ ሆኗል። እንደገና ይላኩ።", approved: "✅ ተከፍቷል። ገጹን ያድሱ (Refresh)።" }[status] || "";
  const box = document.createElement("div");
  box.id = "paywall";
  box.innerHTML = `<div class="pw-card">
    <h2>🔒 ይህ ክፍል ተቆልፏል</h2>
    <p>ሁሉንም ጥያቄዎች ለመክፈት 200 ብር በንግድ ባንክ (CBE) ይክፈሉ።</p>
    <div class="pw-bank">Mengistu Birhan<strong>1000474209637</strong>200 ብር</div>
    <p>ከከፈሉ በኋላ ደረሰኙን ወይም Screenshot ከታች ይላኩ።</p>
    <b>${note}</b>
    <input id="pw-name" placeholder="ሙሉ ስም">
    <input id="pw-phone" placeholder="ስልክ ቁጥር" inputmode="tel">
    <input id="pw-tx" placeholder="Transaction No (ካለ)">
    <input id="pw-file" type="file" accept=".png,.jpg,.jpeg,.pdf">
    <button class="btn primary" id="pw-send">Submit Receipt</button>
    <p id="pw-msg"></p>
    <button class="btn ghost" id="pw-close">ዝጋ</button>
    <small>© 2019 E.C. Developed by Mengistu Birhan. የቅጂ መብቱ የተጠበቀ ነው።</small></div>`;
  document.body.appendChild(box);
  const $ = (id) => box.querySelector("#" + id);
  $("pw-close").onclick = () => box.remove();
  $("pw-send").onclick = () => {
    const file = $("pw-file").files[0];
    if (!file || file.size > 5 * 1024 * 1024) return ($("pw-msg").textContent = "እስከ 5MB የሆነ ፋይል ይምረጡ");
    const reader = new FileReader();
    reader.onload = async () => {
      $("pw-send").disabled = true;
      try {
        const res = await fetch("/api/payment", { method: "POST", body: JSON.stringify({
          student_name: $("pw-name").value, phone: $("pw-phone").value, tx_ref: $("pw-tx").value,
          file_data: reader.result.split(",")[1] }) });
        const out = await res.json();
        if (!res.ok) throw new Error(out.error);
        $("pw-msg").textContent = "✅ ተልኳል። Admin ካረጋገጠ በኋላ ገጹን ያድሱ።";
      } catch (e) {
        $("pw-msg").textContent = e.message;
        $("pw-send").disabled = false;
      }
    };
    reader.readAsDataURL(file);
  };
}

function showAuth() {
  const box = document.createElement("div");
  box.id = "paywall";
  document.body.appendChild(box);
  const views = {
    register: ["ይመዝገቡ", ["name", "email", "password"], "Register", { login: "አካውንት አለኝ (Login)" }],
    login: ["ይግቡ", ["email", "password"], "Login", { register: "አዲስ አካውንት ክፈት", forgot: "Forgot password?" }],
    forgot: ["Password ረሱ?", ["email"], "Code ላክ", { reset: "Code አለኝ", login: "ተመለስ" }],
    reset: ["አዲስ password", ["email", "code", "password"], "Password ቀይር", { login: "ተመለስ" }],
  };
  const hints = { name: "ሙሉ ስም", email: "Email", password: "Password (ቢያንስ 8)", code: "Reset code" };
  const show = (view, message = "", email = "") => {
    const [title, fields, action, links] = views[view];
    box.innerHTML = `<form class="pw-card"><h2>${title}</h2>
      ${fields.map((f) => `<input name="${f}" type="${f === "email" || f === "password" ? f : "text"}" placeholder="${hints[f]}" required>`).join("")}
      <p><b>ይህ ሲስተም ለ Software Engineering ተማሪዎች ብቻ ነው። ሌሎች department ዎችን በቅርቡ እናካትታለን።</b></p>
      ${view === "register" ? '<label><input type="checkbox" name="se" value="yes" required style="width:auto"> የ Software Engineering ተማሪ ነኝ</label>' : ""}
      <button class="btn primary">${action}</button><p class="pw-note"></p>
      ${Object.entries(links).map(([v, label]) => `<button type="button" class="btn ghost" data-view="${v}">${label}</button>`).join("")}
      <small>© 2019 E.C. Developed by Mengistu Birhan.</small></form>`;
    const form = box.querySelector("form"), note = form.querySelector(".pw-note");
    note.textContent = message;
    form.elements.email.value = email;
    form.querySelectorAll("[data-view]").forEach((b) => (b.onclick = () => show(b.dataset.view, "", form.elements.email.value)));
    form.onsubmit = async (e) => {
      e.preventDefault();
      const body = Object.fromEntries(new FormData(form));
      const res = await rawFetch("/api/" + view, { method: "POST", body: JSON.stringify(body) });
      const out = await res.json();
      if (!res.ok) return (note.textContent = out.error);
      if (view === "forgot") return show("reset", out.message, body.email);
      localStorage.setItem(TOKEN_KEY, out.token);
      location.reload();
    };
  };
  show("login");
}

(async () => {
  const res = await fetch("/api/me");
  if (res.status === 401) return showAuth();
  const out = document.createElement("button");
  out.className = "btn ghost";
  const me = await res.json();
  out.textContent = `${me.name} · Logout`;
  const mark = document.createElement("div");
  mark.className = "watermark";
  for (let i = 0; i < 40; i++) mark.appendChild(document.createElement("span")).textContent = me.email;
  document.body.appendChild(mark);
  for (const type of ["copy", "cut", "contextmenu"])
    document.addEventListener(type, (e) => e.target.closest("input") || e.preventDefault());
  out.onclick = () => { localStorage.removeItem(TOKEN_KEY); location.reload(); };
  document.querySelector("#screen-home .studio-footer").prepend(out);
})();
