import streamlit as st

# =========================================================
# INCREDIBLE MARKET TERMINAL — PASSWORDLESS OTP LOGIN
# Email OTP: Resend + secure backend + Firebase custom token
# Mobile OTP: Firebase Phone Authentication
# =========================================================

FIREBASE_CONFIG = {
    "apiKey": "AIzaSyCsCyCnEaRJyALVlCX3zk3l0zuSRboAI1Q",
    "authDomain": "incredible-market-terminal.firebaseapp.com",
    "projectId": "incredible-market-terminal",
    "storageBucket": "incredible-market-terminal.firebasestorage.app",
    "messagingSenderId": "185300101049",
    "appId": "1:185300101049:web:35c9dc1329476383b23868",
    "measurementId": "G-EMLY3WVDXB",
}

PAYMENT_API_URL = "https://imt-payment-api.onrender.com"

HTML = """
<div class="imt-auth">
  <h2>Incredible Market Terminal</h2>
  <p class="sub">Sign in securely without a password</p>

  <div class="method-row">
    <button id="imt-email-tab" class="method active" type="button">Email Login</button>
    <button id="imt-mobile-tab" class="method" type="button">Mobile Login</button>
  </div>

  <section id="imt-email-panel">
    <label for="imt-email">Email address</label>
    <input id="imt-email" type="email" placeholder="Enter your email address" autocomplete="email">
    <button id="imt-email-send" class="primary" type="button">Send Email OTP</button>
    <div id="imt-email-otp-wrap" hidden>
      <label for="imt-email-otp">6-digit email OTP</label>
      <input id="imt-email-otp" type="text" inputmode="numeric" maxlength="6" placeholder="Enter 6-digit OTP" autocomplete="one-time-code">
      <button id="imt-email-verify" class="primary" type="button">Verify & Login</button>
      <button id="imt-email-resend" class="secondary" type="button">Resend OTP</button>
    </div>
  </section>

  <section id="imt-mobile-panel" hidden>
    <label for="imt-phone">Indian mobile number</label>
    <div class="phone-row"><span>+91</span><input id="imt-phone" type="tel" inputmode="numeric" maxlength="10" placeholder="10-digit mobile number" autocomplete="tel-national"></div>
    <button id="imt-mobile-send" class="primary" type="button">Send Mobile OTP</button>
    <div id="imt-mobile-otp-wrap" hidden>
      <label for="imt-mobile-otp">6-digit mobile OTP</label>
      <input id="imt-mobile-otp" type="text" inputmode="numeric" maxlength="6" placeholder="Enter 6-digit OTP" autocomplete="one-time-code">
      <button id="imt-mobile-verify" class="primary" type="button">Verify & Login</button>
    </div>
    <div id="imt-recaptcha"></div>
  </section>
  <p id="imt-message" role="status" aria-live="polite"></p>
</div>
"""

CSS = """
.imt-auth{font-family:var(--st-font);color:var(--st-text-color);max-width:520px;margin:0 auto;padding:4px 2px}
.imt-auth h2{font-size:23px;font-weight:700;margin:0 0 4px}
.imt-auth .sub{opacity:.72;margin:0 0 18px;font-size:14px}
.imt-auth label{display:block;font-weight:600;margin:15px 0 7px;font-size:14px}
.imt-auth input{box-sizing:border-box;width:100%;min-width:0;padding:12px;border:1px solid var(--st-border-color);border-radius:9px;background:var(--st-background-color);color:var(--st-text-color);font-size:16px}
.imt-auth .method-row{display:flex;gap:8px;margin:12px 0 18px}
.imt-auth button{border:0;border-radius:9px;padding:12px;font-size:15px;font-weight:600;cursor:pointer}
.imt-auth .method{flex:1;background:var(--st-secondary-background-color);color:var(--st-text-color);border:1px solid var(--st-border-color)}
.imt-auth .method.active{background:var(--st-primary-color);color:white;border-color:var(--st-primary-color)}
.imt-auth .primary{width:100%;margin-top:13px;background:var(--st-primary-color);color:white}
.imt-auth .secondary{width:100%;margin-top:8px;background:var(--st-secondary-background-color);color:var(--st-text-color);border:1px solid var(--st-border-color)}
.imt-auth button:disabled{opacity:.55;cursor:not-allowed}
.imt-auth .phone-row{display:flex;gap:8px;align-items:stretch}
.imt-auth .phone-row span{display:flex;align-items:center;padding:0 13px;border:1px solid var(--st-border-color);border-radius:9px;font-weight:600}
.imt-auth #imt-message{margin-top:14px;font-size:14px;white-space:pre-wrap;min-height:20px}
"""

JS = r"""
export default function(component) {
  const { parentElement, data, setStateValue } = component;
  const $ = (selector) => parentElement.querySelector(selector);
  const emailTab = $("#imt-email-tab"), mobileTab = $("#imt-mobile-tab");
  const emailPanel = $("#imt-email-panel"), mobilePanel = $("#imt-mobile-panel");
  const message = $("#imt-message");
  const STORE_KEY = "__imt_passwordless_auth_v1";

  if (!window[STORE_KEY]) window[STORE_KEY] = {
    app: null, auth: null, authModule: null, verifier: null,
    confirmation: null, recaptchaNode: null, initializing: null,
    emailBusy: false, mobileBusy: false, emailSent: false
  };
  const state = window[STORE_KEY];

  function say(text, error=false) {
    message.textContent = text;
    message.style.color = error ? "#d04444" : "var(--st-text-color)";
  }
  function setBusy(button, busy, label) {
    button.disabled = busy;
    if (busy) button.dataset.oldText = button.textContent;
    button.textContent = busy ? label : (button.dataset.oldText || button.textContent);
  }
  function showMethod(method) {
    const email = method === "email";
    emailPanel.hidden = !email;
    mobilePanel.hidden = email;
    emailTab.classList.toggle("active", email);
    mobileTab.classList.toggle("active", !email);
    say("");
  }

  async function initFirebase() {
    if (state.auth) return;
    if (state.initializing) return state.initializing;
    state.initializing = (async () => {
      const appMod = await import("https://www.gstatic.com/firebasejs/11.10.0/firebase-app.js");
      const authMod = await import("https://www.gstatic.com/firebasejs/11.10.0/firebase-auth.js");
      state.app = appMod.getApps().length ? appMod.getApp() : appMod.initializeApp(data.firebaseConfig);
      state.authModule = authMod;
      state.auth = authMod.getAuth(state.app);
      state.auth.languageCode = "en";
      try { await authMod.setPersistence(state.auth, authMod.browserLocalPersistence); } catch (e) { console.warn("Firebase persistence setting:", e); }
    })();
    try { await state.initializing; } finally { state.initializing = null; }
  }

  function publishLogin(user, method) {
    return user.getIdToken(true).then((idToken) => {
      const authData = {
        idToken,
        uid: user.uid,
        email: user.email || null,
        phoneNumber: user.phoneNumber || null,
        loginMethod: method
      };
      setStateValue("auth", authData);
      say("Login successful.");
    });
  }

  async function sendEmailOTP() {
    if (state.emailBusy) return;
    const email = $("#imt-email").value.trim().toLowerCase();
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) return say("Enter a valid email address.", true);
    const button = $("#imt-email-send");
    state.emailBusy = true; setBusy(button, true, "Sending OTP..."); say("Sending OTP to your email...");
    try {
      const response = await fetch(data.apiBaseUrl + "/auth/email/send-otp", {
        method: "POST", headers: {"Content-Type":"application/json"},
        body: JSON.stringify({email})
      });
      const payload = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(payload.detail || "Unable to send OTP. Please try again.");
      state.emailSent = true;
      $("#imt-email-otp-wrap").hidden = false;
      $("#imt-email").disabled = true;
      say("OTP sent. Check your inbox and spam folder. It expires in 5 minutes.");
      $("#imt-email-otp").focus();
    } catch (error) { say(error.message || "Email OTP request failed.", true); }
    finally { state.emailBusy = false; setBusy(button, false); }
  }

  async function verifyEmailOTP() {
    if (state.emailBusy) return;
    const email = $("#imt-email").value.trim().toLowerCase();
    const otp = $("#imt-email-otp").value.trim();
    if (!/^\d{6}$/.test(otp)) return say("Enter the 6-digit email OTP.", true);
    const button = $("#imt-email-verify");
    state.emailBusy = true; setBusy(button, true, "Verifying..."); say("Verifying email OTP...");
    try {
      const response = await fetch(data.apiBaseUrl + "/auth/email/verify-otp", {
        method: "POST", headers: {"Content-Type":"application/json"},
        body: JSON.stringify({email, otp})
      });
      const payload = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(payload.detail || "OTP verification failed.");
      if (!payload.custom_token) throw new Error("Secure login token was not returned by the server.");
      await initFirebase();
      const credential = await state.authModule.signInWithCustomToken(state.auth, payload.custom_token);
      await publishLogin(credential.user, "email");
    } catch (error) { say(error.message || "Email verification failed.", true); }
    finally { state.emailBusy = false; setBusy(button, false); }
  }

  async function resendEmailOTP() {
    // Reuse the same send endpoint; the server enforces a 60-second cooldown.
    await sendEmailOTP();
  }

  async function initPhoneRecaptcha() {
    await initFirebase();
    if (state.verifier) return;
    const host = $("#imt-recaptcha");
    host.innerHTML = "";
    const node = document.createElement("div");
    node.id = "imt-phone-recaptcha-widget";
    host.appendChild(node);
    state.recaptchaNode = node;
    state.verifier = new state.authModule.RecaptchaVerifier(state.auth, node, {size:"normal"});
    await state.verifier.render();
  }

  async function sendMobileOTP() {
    if (state.mobileBusy) return;
    const phone = $("#imt-phone").value.replace(/\D/g, "");
    if (!/^[6-9]\d{9}$/.test(phone)) return say("Enter a valid 10-digit Indian mobile number.", true);
    const button = $("#imt-mobile-send");
    state.mobileBusy = true; setBusy(button, true, "Sending OTP..."); say("Preparing mobile verification...");
    try {
      await initPhoneRecaptcha();
      state.confirmation = await state.authModule.signInWithPhoneNumber(state.auth, "+91" + phone, state.verifier);
      $("#imt-mobile-otp-wrap").hidden = false;
      $("#imt-phone").disabled = true;
      say("Mobile OTP sent. Enter the code received by SMS.");
      $("#imt-mobile-otp").focus();
    } catch (error) {
      console.error("Firebase phone OTP error:", error);
      say(error.message || "Unable to send mobile OTP. Check Firebase Phone Authentication and billing settings.", true);
      try { if (state.verifier) await state.verifier.clear(); } catch (_) {}
      state.verifier = null; state.confirmation = null;
      $("#imt-recaptcha").innerHTML = "";
      $("#imt-phone").disabled = false;
    } finally { state.mobileBusy = false; setBusy(button, false); }
  }

  async function verifyMobileOTP() {
    if (!state.confirmation) return say("Request a mobile OTP first.", true);
    const code = $("#imt-mobile-otp").value.trim();
    if (!/^\d{6}$/.test(code)) return say("Enter the 6-digit mobile OTP.", true);
    const button = $("#imt-mobile-verify");
    setBusy(button, true, "Verifying..."); say("Verifying mobile OTP...");
    try {
      const result = await state.confirmation.confirm(code);
      await publishLogin(result.user, "mobile");
    } catch (error) {
      console.error("Mobile OTP verification error:", error);
      say(error.message || "Incorrect or expired mobile OTP.", true);
    } finally { setBusy(button, false); }
  }

  emailTab.addEventListener("click", () => showMethod("email"));
  mobileTab.addEventListener("click", () => showMethod("mobile"));
  $("#imt-email-send").addEventListener("click", sendEmailOTP);
  $("#imt-email-verify").addEventListener("click", verifyEmailOTP);
  $("#imt-email-resend").addEventListener("click", resendEmailOTP);
  $("#imt-mobile-send").addEventListener("click", sendMobileOTP);
  $("#imt-mobile-verify").addEventListener("click", verifyMobileOTP);

  // Keep login method selection stable across Streamlit component reruns.
  showMethod("email");
}
"""

login_component = st.components.v2.component(
    name="imt_passwordless_otp_login",
    html=HTML,
    css=CSS,
    js=JS,
)


def render_firebase_login():
    """Render passwordless Email Login / Mobile Login and return verified auth data."""
    result = login_component(
        data={
            "firebaseConfig": FIREBASE_CONFIG,
            "apiBaseUrl": PAYMENT_API_URL,
        },
        default={"auth": None},
        on_auth_change=lambda: None,
        key="imt_passwordless_otp_login",
        width="stretch",
        height=570,
    )

    if result.auth:
        auth_data = dict(result.auth)
        st.session_state["imt_firebase_auth"] = auth_data
        return auth_data

    return st.session_state.get("imt_firebase_auth")


def logout_firebase_user():
    """Clear the Streamlit-side login state. Firebase browser sign-out is handled by app UI."""
    st.session_state.pop("imt_firebase_auth", None)
