import streamlit as st

# =========================================================
# INCREDIBLE LEARNING ACADEMY — PASSWORDLESS STUDENT LOGIN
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
  <div id="imt-login-view">
    <div class="sub-acc-label">Student Account</div>

    <section id="imt-email-panel">
      <div class="auth-row">
        <div class="field">
          <svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="8" r="4"/><path d="M4 21c0-4 3.6-7 8-7s8 3 8 7"/></svg>
          <input id="imt-email" type="email" placeholder="Email address" autocomplete="email">
        </div>
        <div class="field has-eye">
          <svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="4" y="10" width="16" height="11" rx="2"/><path d="M8 10V7a4 4 0 0 1 8 0v3"/></svg>
          <input id="imt-email-otp" type="password" inputmode="numeric" maxlength="6" placeholder="6-digit OTP" autocomplete="one-time-code" disabled>
          <button class="eye" type="button" data-eye="imt-email-otp" aria-label="Show or hide OTP">
            <svg viewBox="0 0 24 24" width="19" height="19" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M1.5 12S5.5 5 12 5s10.5 7 10.5 7-4 7-10.5 7S1.5 12 1.5 12z"/><circle cx="12" cy="12" r="3"/></svg>
          </button>
        </div>
        <button id="imt-email-send" class="go-btn" type="button">Send OTP</button>
        <button id="imt-email-verify" class="go-btn" type="button" hidden>Login</button>
      </div>
      <div class="link-row">
        <button id="imt-mobile-tab" class="link" type="button">Login with mobile</button>
        <button id="imt-email-resend" class="link" type="button" hidden>Resend OTP</button>
      </div>
    </section>

    <section id="imt-mobile-panel" hidden>
      <div class="auth-row">
        <div class="field">
          <span class="prefix">+91</span>
          <input id="imt-phone" class="has-prefix" type="tel" inputmode="numeric" maxlength="10" placeholder="Mobile" autocomplete="tel-national">
        </div>
        <div class="field has-eye">
          <svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="4" y="10" width="16" height="11" rx="2"/><path d="M8 10V7a4 4 0 0 1 8 0v3"/></svg>
          <input id="imt-mobile-otp" type="password" inputmode="numeric" maxlength="6" placeholder="6-digit OTP" autocomplete="one-time-code" disabled>
          <button class="eye" type="button" data-eye="imt-mobile-otp" aria-label="Show or hide OTP">
            <svg viewBox="0 0 24 24" width="19" height="19" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M1.5 12S5.5 5 12 5s10.5 7 10.5 7-4 7-10.5 7S1.5 12 1.5 12z"/><circle cx="12" cy="12" r="3"/></svg>
          </button>
        </div>
        <button id="imt-mobile-send" class="go-btn" type="button">Send OTP</button>
        <button id="imt-mobile-verify" class="go-btn" type="button" hidden>Login</button>
      </div>
      <div class="link-row">
        <button id="imt-email-tab" class="link" type="button">Login with email</button>
      </div>
      <!-- Firebase invisible reCAPTCHA is anchored to the Send OTP button. -->
    </section>
  </div>

  <div id="imt-signed-in-view" hidden>
    <div class="signed-row">
      <div id="imt-identity" class="identity"></div>
      <button id="imt-logout" class="go-btn logout" type="button">Logout</button>
    </div>
  </div>
  <p id="imt-message" role="status" aria-live="polite"></p>
</div>
"""

CSS = """
.imt-auth{font-family:'DM Sans',var(--st-font),sans-serif;color:#0f1d33;width:100%;max-width:100%;margin:0;padding:0;box-sizing:border-box}
.imt-auth .sub-acc-label{font-size:14px;font-weight:800;color:#0f1d33;margin:0 0 7px}
.imt-auth .auth-row{display:flex;flex-wrap:nowrap;gap:8px;align-items:center;width:100%}
.imt-auth .field{position:relative;flex:1 1 0;min-width:0;display:flex;align-items:center}
.imt-auth .field .ic{position:absolute;left:10px;width:17px;height:17px;color:#1e293b;pointer-events:none}
.imt-auth .field .prefix{position:absolute;left:10px;font-size:13px;font-weight:700;color:#334155;pointer-events:none}
.imt-auth input{box-sizing:border-box;width:100%;min-width:0;height:44px;padding:0 10px 0 34px;border:1px solid #cbd5e1;border-radius:9px;background:#ffffff;color:#0f1d33;font-size:14px;font-weight:500}
.imt-auth input.has-prefix{padding-left:40px}
.imt-auth .has-eye input{padding-right:36px}
.imt-auth input::placeholder{color:#64748b}
.imt-auth input:disabled{background:#f8fafc;color:#94a3b8}
.imt-auth input:focus{outline:none;border-color:#067a46;box-shadow:0 0 0 2px rgba(6,122,70,.12)}
.imt-auth .eye{position:absolute;right:6px;display:flex;align-items:center;justify-content:center;padding:4px;border:0;background:transparent;color:#334155;cursor:pointer}
.imt-auth .go-btn{flex:0 0 auto;min-width:78px;height:44px;padding:0 14px;border:0;border-radius:9px;background:linear-gradient(180deg,#0a8a4a,#056b3a);color:#ffffff;font-size:14px;font-weight:800;cursor:pointer;white-space:nowrap;box-shadow:0 3px 8px rgba(6,107,58,.22)}
.imt-auth .go-btn:disabled{opacity:.55;cursor:not-allowed}
.imt-auth .link-row{display:flex;align-items:center;justify-content:space-between;margin:9px 0 0}
.imt-auth .link{border:0;background:transparent;padding:0;color:#067a46;font-size:13px;font-weight:700;cursor:pointer}
.imt-auth .signed-row{display:flex;flex-wrap:nowrap;gap:8px;align-items:center}
.imt-auth .identity{flex:1 1 auto;min-width:0;padding:11px 12px;border:1px solid #cbd5e1;border-radius:9px;background:#f8fafc;overflow-wrap:anywhere;font-size:13px;font-weight:700;color:#0f1d33}
.imt-auth #imt-message{margin:5px 0 0;font-size:11.5px;line-height:1.25;white-space:pre-wrap}
.imt-auth #imt-message:empty{display:none}
.imt-auth [hidden]{display:none!important}
html,body{margin:0!important;padding:0!important;background:transparent!important;overflow:hidden!important}
"""

JS = r"""
export default function(component) {
  const { parentElement, data, setStateValue } = component;
  const $ = (selector) => parentElement.querySelector(selector);
  const emailTab = $("#imt-email-tab"), mobileTab = $("#imt-mobile-tab");
  const emailPanel = $("#imt-email-panel"), mobilePanel = $("#imt-mobile-panel");
  const loginView = $("#imt-login-view"), signedInView = $("#imt-signed-in-view");
  const message = $("#imt-message");

  // Firebase app/auth are shared; verifier and confirmation are owned by
  // this mounted component instance and are never cleared during verification.
  const STORE_KEY = "__imt_firebase_auth_shared_v4";
  if (!window[STORE_KEY]) {
    window[STORE_KEY] = { app: null, auth: null, authModule: null, initializing: null, authUnsubscribe: null };
  }
  const shared = window[STORE_KEY];
  let disposed = false;
  let verifier = null;
  let confirmation = null;
  let emailBusy = false;
  let mobileBusy = false;
  let authListener = null;

  function say(text, isError = false) {
    if (disposed || !message || !message.isConnected) return;
    message.textContent = text;
    message.style.color = isError ? "#d04444" : "#334155";
  }

  function busy(button, value, label) {
    if (!button) return;
    if (value) {
      if (!button.dataset.originalText) button.dataset.originalText = button.textContent;
      button.disabled = true;
      button.textContent = label;
    } else {
      button.disabled = false;
      button.textContent = button.dataset.originalText || button.textContent;
    }
  }

  function showMethod(method) {
    const isEmail = method === "email";
    emailPanel.hidden = !isEmail;
    mobilePanel.hidden = isEmail;
    emailTab.classList.toggle("active", isEmail);
    mobileTab.classList.toggle("active", !isEmail);
    say("");
  }

  async function showSignedIn(user) {
    if (disposed) return;
    loginView.hidden = true;
    signedInView.hidden = false;
    $("#imt-identity").textContent = user.email || user.phoneNumber || "Verified account";
  }

  function showLogin() {
    if (disposed) return;
    signedInView.hidden = true;
    loginView.hidden = false;
  }

  async function initFirebase() {
    if (shared.auth) return;
    if (shared.initializing) return shared.initializing;
    shared.initializing = (async () => {
      const appMod = await import("https://www.gstatic.com/firebasejs/11.10.0/firebase-app.js");
      const authMod = await import("https://www.gstatic.com/firebasejs/11.10.0/firebase-auth.js");
      shared.app = appMod.getApps().length ? appMod.getApp() : appMod.initializeApp(data.firebaseConfig);
      shared.authModule = authMod;
      shared.auth = authMod.getAuth(shared.app);
      shared.auth.languageCode = "en";
      await authMod.setPersistence(shared.auth, authMod.browserLocalPersistence);
    })();
    try { await shared.initializing; }
    finally { shared.initializing = null; }
  }

  async function publishLogin(user, method) {
    const idToken = await user.getIdToken(true);
    if (disposed) return;
    setStateValue("auth", {
      idToken,
      uid: user.uid,
      email: user.email || null,
      phoneNumber: user.phoneNumber || null,
      loginMethod: method
    });
    showSignedIn(user);
    say("Login successful.");
  }

  async function sendEmailOTP() {
    if (emailBusy) return;
    const email = $("#imt-email").value.trim().toLowerCase();
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) return say("Enter a valid email address.", true);
    const button = $("#imt-email-send");
    emailBusy = true;
    busy(button, true, "Sending...");
    say("Sending OTP to your email...");
    try {
      const response = await fetch(data.apiBaseUrl + "/auth/email/send-otp", {
        method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({email})
      });
      const payload = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(payload.detail || "Unable to send OTP. Please try again.");
      if (disposed) return;
      $("#imt-email-otp").disabled = false;
      $("#imt-email-send").hidden = true;
      $("#imt-email-verify").hidden = false;
      $("#imt-email-resend").hidden = false;
      $("#imt-email").disabled = true;
      say("OTP sent. Check your inbox and spam folder. Expires in 5 minutes.");
      $("#imt-email-otp").focus();
    } catch (error) { say(error.message || "Email OTP request failed.", true); }
    finally { emailBusy = false; busy(button, false); }
  }

  async function verifyEmailOTP() {
    if (emailBusy) return;
    const email = $("#imt-email").value.trim().toLowerCase();
    const otp = $("#imt-email-otp").value.trim();
    if (!/^\d{6}$/.test(otp)) return say("Enter the 6-digit email OTP.", true);
    const button = $("#imt-email-verify");
    emailBusy = true;
    busy(button, true, "Verifying...");
    say("Verifying email OTP...");
    try {
      const response = await fetch(data.apiBaseUrl + "/auth/email/verify-otp", {
        method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({email, otp})
      });
      const payload = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(payload.detail || "OTP verification failed.");
      if (!payload.custom_token) throw new Error("Secure login token was not returned by the server.");
      await initFirebase();
      const credential = await shared.authModule.signInWithCustomToken(shared.auth, payload.custom_token);
      await publishLogin(credential.user, "email");
    } catch (error) { say(error.message || "Email verification failed.", true); }
    finally { emailBusy = false; busy(button, false); }
  }

  async function makePhoneVerifier() {
    await initFirebase();
    if (disposed) throw new Error("Login panel was closed. Refresh the page and try again.");
    if (verifier) return verifier;

    const sendButton = $("#imt-mobile-send");
    if (!sendButton || !sendButton.isConnected) {
      throw new Error("Mobile login button is not attached. Refresh the page and try again.");
    }
    verifier = new shared.authModule.RecaptchaVerifier(
      shared.auth,
      sendButton,
      { size: "invisible" }
    );
    return verifier;
  }

  async function sendMobileOTP() {
    if (mobileBusy) return;
    const phone = $("#imt-phone").value.replace(/\D/g, "");
    if (!/^[6-9]\d{9}$/.test(phone)) return say("Enter a valid 10-digit Indian mobile number.", true);
    const button = $("#imt-mobile-send");
    mobileBusy = true;
    busy(button, true, "Preparing...");
    say("Preparing secure mobile verification...");
    try {
      const appVerifier = await makePhoneVerifier();
      if (disposed) return;
      busy(button, true, "Sending...");
      confirmation = await shared.authModule.signInWithPhoneNumber(
        shared.auth,
        "+91" + phone,
        appVerifier
      );
      if (disposed) return;
      $("#imt-mobile-otp").disabled = false;
      $("#imt-mobile-send").hidden = true;
      $("#imt-mobile-verify").hidden = false;
      $("#imt-phone").disabled = true;
      say("Mobile OTP sent. Enter the code received by SMS.");
      $("#imt-mobile-otp").focus();
    } catch (error) {
      console.error("Firebase phone OTP error:", error);
      confirmation = null;
      say(error.message || "Unable to send mobile OTP. Please try again.", true);
    } finally {
      mobileBusy = false;
      if (!disposed) busy(button, false);
    }
  }

  async function verifyMobileOTP() {
    if (!confirmation) return say("Request a mobile OTP first.", true);
    const code = $("#imt-mobile-otp").value.trim();
    if (!/^\d{6}$/.test(code)) return say("Enter the 6-digit mobile OTP.", true);
    const button = $("#imt-mobile-verify");
    busy(button, true, "Verifying...");
    say("Verifying mobile OTP...");
    try {
      const result = await confirmation.confirm(code);
      await publishLogin(result.user, "mobile");
    } catch (error) {
      console.error("Mobile OTP verification error:", error);
      say(error.message || "Incorrect or expired mobile OTP.", true);
    } finally { if (!disposed) busy(button, false); }
  }

  async function logout() {
    const button = $("#imt-logout");
    busy(button, true, "Signing out...");
    try {
      await initFirebase();
      confirmation = null;
      await shared.authModule.signOut(shared.auth);
      setStateValue("auth", {signedOut: true});
      resetAuthForm();
      showLogin();
      say("You have been signed out.");
    } catch (error) {
      console.error("Firebase logout error:", error);
      say(error.message || "Unable to sign out. Please try again.", true);
    } finally { if (!disposed) busy(button, false); }
  }

  function resetAuthForm() {
    ["#imt-email", "#imt-phone"].forEach((id) => { const el = $(id); if (el) { el.value = ""; el.disabled = false; } });
    ["#imt-email-otp", "#imt-mobile-otp"].forEach((id) => { const el = $(id); if (el) { el.value = ""; el.disabled = true; el.type = "password"; } });
    $("#imt-email-send").hidden = false;  $("#imt-email-verify").hidden = true;  $("#imt-email-resend").hidden = true;
    $("#imt-mobile-send").hidden = false; $("#imt-mobile-verify").hidden = true;
    confirmation = null;
  }

  parentElement.querySelectorAll("[data-eye]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const input = $("#" + btn.dataset.eye);
      if (input) input.type = input.type === "password" ? "text" : "password";
    });
  });
  $("#imt-email-otp").addEventListener("keydown", (e) => { if (e.key === "Enter") verifyEmailOTP(); });
  $("#imt-mobile-otp").addEventListener("keydown", (e) => { if (e.key === "Enter") verifyMobileOTP(); });

  const handlers = {
    emailTab: () => showMethod("email"),
    mobileTab: () => showMethod("mobile"),
    emailSend: sendEmailOTP,
    emailVerify: verifyEmailOTP,
    emailResend: sendEmailOTP,
    mobileSend: sendMobileOTP,
    mobileVerify: verifyMobileOTP,
    logout
  };
  emailTab.addEventListener("click", handlers.emailTab);
  mobileTab.addEventListener("click", handlers.mobileTab);
  $("#imt-email-send").addEventListener("click", handlers.emailSend);
  $("#imt-email-verify").addEventListener("click", handlers.emailVerify);
  $("#imt-email-resend").addEventListener("click", handlers.emailResend);
  $("#imt-mobile-send").addEventListener("click", handlers.mobileSend);
  $("#imt-mobile-verify").addEventListener("click", handlers.mobileVerify);
  $("#imt-logout").addEventListener("click", handlers.logout);

  showMethod("email");

  initFirebase().then(() => {
    if (disposed) return;
    if (shared.authUnsubscribe) shared.authUnsubscribe();
    authListener = shared.authModule.onAuthStateChanged(shared.auth, async (user) => {
      if (disposed) return;
      if (user) {
        try {
          const idToken = await user.getIdToken();
          if (disposed) return;
          setStateValue("auth", {
            idToken, uid: user.uid, email: user.email || null,
            phoneNumber: user.phoneNumber || null,
            loginMethod: user.email ? "email" : "mobile"
          });
          showSignedIn(user);
          say("You are signed in.");
        } catch (error) {
          console.error("Unable to refresh Firebase login:", error);
          say("Your login could not be refreshed. Please sign in again.", true);
        }
      } else {
        showLogin();
      }
    });
    shared.authUnsubscribe = authListener;
  }).catch((error) => {
    console.error("Firebase initialization failed:", error);
    say(error.message || "Unable to initialize secure login.", true);
  });

  return () => {
    disposed = true;
    emailTab.removeEventListener("click", handlers.emailTab);
    mobileTab.removeEventListener("click", handlers.mobileTab);
    $("#imt-email-send").removeEventListener("click", handlers.emailSend);
    $("#imt-email-verify").removeEventListener("click", handlers.emailVerify);
    $("#imt-email-resend").removeEventListener("click", handlers.emailResend);
    $("#imt-mobile-send").removeEventListener("click", handlers.mobileSend);
    $("#imt-mobile-verify").removeEventListener("click", handlers.mobileVerify);
    $("#imt-logout").removeEventListener("click", handlers.logout);
    if (authListener) {
      authListener();
      if (shared.authUnsubscribe === authListener) shared.authUnsubscribe = null;
    }
    if (verifier) {
      try { verifier.clear(); } catch (error) { console.warn("CAPTCHA cleanup:", error); }
      verifier = null;
    }
  };
}
"""

login_component = st.components.v2.component(
    name="imt_passwordless_otp_login",
    html=HTML,
    css=CSS,
    js=JS,
    isolate_styles=False,
)


def render_firebase_login():
    """Render passwordless login and restore Firebase's browser-persisted session."""
    signed_in = bool(
        isinstance(st.session_state.get("imt_firebase_auth"), dict)
        and st.session_state["imt_firebase_auth"].get("idToken")
    )
    component_height = 60 if signed_in else 132
    result = login_component(
        data={
            "firebaseConfig": FIREBASE_CONFIG,
            "apiBaseUrl": PAYMENT_API_URL,
        },
        default={"auth": None},
        on_auth_change=lambda: None,
        key="imt_passwordless_otp_login",
        width="stretch",
        height=component_height,
    )

    auth_data = getattr(result, "auth", None)
    if auth_data is None and isinstance(result, dict):
        auth_data = result.get("auth")
    if isinstance(auth_data, dict):
        if auth_data.get("signedOut"):
            st.session_state.pop("imt_firebase_auth", None)
            return None
        if auth_data.get("idToken") and auth_data.get("uid"):
            st.session_state["imt_firebase_auth"] = dict(auth_data)
            return dict(auth_data)

    return st.session_state.get("imt_firebase_auth")


def logout_firebase_user():
    """Clear Streamlit-side auth data; browser sign-out is handled by the component."""
    st.session_state.pop("imt_firebase_auth", None)