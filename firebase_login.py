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
  <div id="imt-login-view">
    <div class="top-auth-bar">
      <span class="sub-acc-label">Subscriber Account</span>
      <div class="method-row">
        <button id="imt-email-tab" class="method active" type="button">Email Login</button>
        <button id="imt-mobile-tab" class="method" type="button">Mobile Login</button>
      </div>
    </div>
    <section id="imt-email-panel">
      <div class="inline-row">
        <div class="input-icon-wrap">
          <span class="field-icon" aria-hidden="true">👤</span>
          <input id="imt-email" type="email" placeholder="Enter subscriber email" autocomplete="email">
        </div>
        <button id="imt-email-send" class="primary compact-btn" type="button">Send OTP</button>
      </div>
      <div id="imt-email-otp-wrap" hidden>
        <div class="inline-row" style="margin-top:6px;">
          <input id="imt-email-otp" type="text" inputmode="numeric" maxlength="6" placeholder="6-digit OTP" autocomplete="one-time-code">
          <button id="imt-email-verify" class="primary compact-btn" type="button">Login</button>
          <button id="imt-email-resend" class="secondary compact-btn" type="button">Resend</button>
        </div>
      </div>
    </section>
    <section id="imt-mobile-panel" hidden>
      <div class="inline-row">
        <div class="phone-row"><span>+91</span><input id="imt-phone" type="tel" inputmode="numeric" maxlength="10" placeholder="10-digit mobile" autocomplete="tel-national"></div>
        <button id="imt-mobile-send" class="primary compact-btn" type="button">Send OTP</button>
      </div>
      <div id="imt-mobile-otp-wrap" hidden>
        <div class="inline-row" style="margin-top:6px;">
          <input id="imt-mobile-otp" type="text" inputmode="numeric" maxlength="6" placeholder="6-digit OTP" autocomplete="one-time-code">
          <button id="imt-mobile-verify" class="primary compact-btn" type="button">Login</button>
        </div>
      </div>
      <!-- Firebase invisible reCAPTCHA is anchored to the Send OTP button. -->
    </section>
  </div>
  <div id="imt-signed-in-view" hidden>
    <div class="signed-row">
      <div id="imt-identity" class="identity"></div>
      <button id="imt-logout" class="secondary logout compact-btn" type="button">Logout</button>
    </div>
  </div>
  <p id="imt-message" role="status" aria-live="polite"></p>
</div>
"""

CSS = """
.imt-auth{font-family:'DM Sans',var(--st-font),sans-serif;color:#0f1d33;width:100%;max-width:100%;margin:0;padding:0;box-sizing:border-box}
.imt-auth .top-auth-bar{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:6px 8px;margin:0 0 8px;width:100%}
.imt-auth .sub-acc-label{font-size:12.5px;font-weight:700;color:#0f1d33;white-space:nowrap;line-height:1.25}
.imt-auth .method-row{display:inline-flex;gap:6px;margin:0;flex-shrink:0}
.imt-auth .method{border:1px solid #cbd5e1;border-radius:7px;padding:3px 10px;font-size:11.5px;font-weight:700;cursor:pointer;background:#f8fafc;color:#475569;min-height:26px;white-space:nowrap;line-height:1.2}
.imt-auth .method.active{background:#067a46;color:#ffffff;border-color:#067a46}
.imt-auth .inline-row{display:flex;flex-wrap:nowrap;gap:8px;align-items:center;width:100%;min-width:0}
.imt-auth .input-icon-wrap{position:relative;flex:1 1 auto;min-width:0;display:flex;align-items:center}
.imt-auth .field-icon{position:absolute;left:10px;font-size:13px;opacity:.65;pointer-events:none;line-height:1}
.imt-auth .input-icon-wrap input{padding-left:30px}
.imt-auth input{box-sizing:border-box;width:100%;min-width:0;height:40px;padding:7px 10px;border:1px solid #cbd5e1;border-radius:9px;background:#ffffff;color:#0f1d33;font-size:13px;font-weight:500}
.imt-auth input:focus{outline:none;border-color:#067a46}
.imt-auth button.compact-btn{border:0;border-radius:9px;padding:0 14px;height:40px;font-size:13px;font-weight:700;cursor:pointer;white-space:nowrap;flex-shrink:0;display:inline-flex;align-items:center;justify-content:center}
.imt-auth .primary{background:#067a46;color:#ffffff}
.imt-auth .primary:hover{background:#056338}
.imt-auth .secondary{background:#f1f5f9;color:#1e293b;border:1px solid #cbd5e1}
.imt-auth button:disabled{opacity:.55;cursor:not-allowed}
.imt-auth .phone-row{display:flex;flex:1 1 auto;min-width:0;gap:6px;align-items:center}
.imt-auth .phone-row span{display:flex;align-items:center;justify-content:center;height:40px;padding:0 9px;border:1px solid #cbd5e1;border-radius:9px;background:#f8fafc;font-size:13px;font-weight:700;color:#334155;flex-shrink:0}
.imt-auth .signed-row{display:flex;flex-wrap:nowrap;gap:8px;align-items:center;width:100%;min-width:0}
.imt-auth .identity{flex:1 1 auto;min-width:0;padding:8px 10px;border:1px solid #cbd5e1;border-radius:9px;background:#f8fafc;overflow-wrap:anywhere;font-size:13px;font-weight:700;color:#0f1d33;line-height:1.3}
.imt-auth #imt-message{margin:5px 0 0;font-size:11.5px;line-height:1.3;white-space:pre-wrap}
.imt-auth #imt-message:empty{display:none}
.imt-auth [hidden]{display:none!important}
html,body{margin:0!important;padding:0!important;background:transparent!important;overflow:hidden!important}
@media(max-width:480px){
  .imt-auth .top-auth-bar{gap:6px}
  .imt-auth .sub-acc-label{font-size:12px}
  .imt-auth .method{padding:3px 8px;font-size:11px;min-height:25px}
  .imt-auth .inline-row{gap:6px}
  .imt-auth button.compact-btn{padding:0 11px;height:38px;font-size:12px}
  .imt-auth input{height:38px;font-size:12.5px;padding:6px 8px}
  .imt-auth .input-icon-wrap input{padding-left:28px}
  .imt-auth .phone-row span{height:38px;padding:0 8px;font-size:12px}
}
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
      $("#imt-email-otp-wrap").hidden = false;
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
      $("#imt-mobile-otp-wrap").hidden = false;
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
      showLogin();
      say("You have been signed out.");
    } catch (error) {
      console.error("Firebase logout error:", error);
      say(error.message || "Unable to sign out. Please try again.", true);
    } finally { if (!disposed) busy(button, false); }
  }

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