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
        <button id="imt-email-verify" class="primary" type="button">Verify &amp; Login</button>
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
        <button id="imt-mobile-verify" class="primary" type="button">Verify &amp; Login</button>
      </div>
      <!-- Firebase invisible reCAPTCHA is anchored to the Send OTP button. -->
    </section>
  </div>
  <div id="imt-signed-in-view" hidden>
    <h2 id="imt-account-heading">Subscriber/Admin Account</h2>
    <p class="sub">You are signed in to Incredible Market Terminal.</p>
    <div id="imt-identity" class="identity"></div>
    <button id="imt-logout" class="secondary logout" type="button">Logout</button>
  </div>
  <p id="imt-message" role="status" aria-live="polite"></p>
</div>
"""

CSS = """
.imt-auth{font-family:var(--st-font);color:var(--st-text-color);width:100%;max-width:100%;margin:0;padding:0 2px;box-sizing:border-box}
.imt-auth h2{font-size:19px;line-height:1.25;font-weight:700;margin:0 0 3px}
.imt-auth .sub{opacity:.72;margin:0 0 10px;font-size:12px;line-height:1.35}
.imt-auth label{display:block;font-weight:600;margin:9px 0 5px;font-size:12px}
.imt-auth input{box-sizing:border-box;width:100%;min-width:0;padding:9px 10px;border:1px solid var(--st-border-color);border-radius:8px;background:var(--st-background-color);color:var(--st-text-color);font-size:14px}
.imt-auth .method-row{display:flex;gap:7px;margin:8px 0 10px}
.imt-auth button{border:0;border-radius:8px;padding:9px 10px;font-size:13px;font-weight:600;cursor:pointer;min-height:36px}
.imt-auth .method{flex:1;background:var(--st-secondary-background-color);color:var(--st-text-color);border:1px solid var(--st-border-color)}
.imt-auth .method.active{background:var(--st-primary-color);color:white;border-color:var(--st-primary-color)}
.imt-auth .primary{width:100%;margin-top:9px;background:var(--st-primary-color);color:white}
.imt-auth .secondary{width:100%;margin-top:6px;background:var(--st-secondary-background-color);color:var(--st-text-color);border:1px solid var(--st-border-color)}
.imt-auth button:disabled{opacity:.55;cursor:not-allowed}
.imt-auth .phone-row{display:flex;gap:7px;align-items:stretch}
.imt-auth .phone-row span{display:flex;align-items:center;padding:0 10px;border:1px solid var(--st-border-color);border-radius:8px;font-size:13px;font-weight:600}
.imt-auth #imt-message{margin-top:8px;font-size:12px;line-height:1.35;white-space:pre-wrap;min-height:0}
.imt-auth .identity{padding:10px;border:1px solid var(--st-border-color);border-radius:8px;background:var(--st-secondary-background-color);overflow-wrap:anywhere;font-size:13px;font-weight:600}
.imt-auth .logout{margin-top:9px}
.imt-auth #imt-signed-in-view{padding:0;margin:0}
.imt-auth #imt-signed-in-view h2,.imt-auth #imt-signed-in-view .sub{display:none!important}
.imt-auth #imt-signed-in-view .sub{margin-bottom:5px}
.imt-auth #imt-identity{margin-top:5px;padding:7px}
.imt-auth #imt-signed-in-view .logout{margin-top:6px;min-height:32px;padding:7px 10px}
.imt-auth #imt-message{margin-top:4px}
.imt-auth #imt-login-view{padding-bottom:4px}
.imt-auth [hidden]{display:none!important}
.imt-auth #imt-signed-in-view{display:block!important;padding:0!important;margin:0!important}
.imt-auth #imt-signed-in-view[hidden]{display:none!important}
.imt-auth #imt-identity{padding:6px!important;margin-top:3px!important}
.imt-auth #imt-signed-in-view .logout{margin-top:5px!important;min-height:30px!important;padding:6px 9px!important}
html,body{margin:0!important;padding:0!important;overflow-x:hidden!important}
@media(max-height:620px){body{overflow-y:auto!important}}
.imt-auth #imt-message:empty{display:none}
@media(max-width:480px){.imt-auth{max-width:100%;width:100%}.imt-auth h2{font-size:18px}.imt-auth label{margin:7px 0 4px}.imt-auth input{padding:10px}.imt-auth button{min-height:40px}}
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
    message.style.color = isError ? "#d04444" : "var(--st-text-color)";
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
    const heading = $("#imt-account-heading");
    if (heading) heading.textContent = "Subscriber Account";
    try {
      const token = await user.getIdToken();
      const response = await fetch(data.apiBaseUrl + "/subscription-status", {
        headers: {"Authorization": "Bearer " + token}
      });
      if (response.ok) {
        const role = await response.json();
        if (heading) heading.textContent = role.is_admin === true ? "Admin Account" : "Subscriber Account";
      }
    } catch (_) { /* Keep safe subscriber label if role verification is unavailable. */ }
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
    busy(button, true, "Sending OTP...");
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
      say("OTP sent. Check your inbox and spam folder. It expires in 5 minutes.");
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

    // Use Firebase's documented invisible verifier anchored to the actual
    // Send OTP button. Do not manually render, empty, or replace a CAPTCHA div.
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
    busy(button, true, "Preparing verification...");
    say("Preparing secure mobile verification...");
    try {
      const appVerifier = await makePhoneVerifier();
      if (disposed) return;
      busy(button, true, "Sending OTP...");
      // Do not call verifier.clear() or replace its button/container while
      // signInWithPhoneNumber is waiting for Firebase reCAPTCHA verification.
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
      // Keep the verifier and its anchor alive after failure. Firebase's
      // verifier can be reused; destroying it here caused detached-widget errors.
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
        // No initial signed-out state update: it would cause an unnecessary rerun.
      }
    });
    shared.authUnsubscribe = authListener;
  }).catch((error) => {
    console.error("Firebase initialization failed:", error);
    say(error.message || "Unable to initialize secure login.", true);
  });

  // Streamlit Components v2 requires cleanup to be RETURNED from this function.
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
    // Only clear the verifier when Streamlit truly unmounts this component.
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
    # OTP screens need room for method selection, inputs and verification controls.
    # Once authenticated, shrink the iframe to the compact identity + logout view.
    component_height = 104 if signed_in else 230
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
