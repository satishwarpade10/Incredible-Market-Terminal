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
  </div>
  <div id="imt-signed-in-view" hidden>
    <h2>Subscriber Account</h2>
    <p class="sub">You are signed in to Incredible Market Terminal.</p>
    <div id="imt-identity" class="identity"></div>
    <button id="imt-logout" class="secondary logout" type="button">Logout</button>
  </div>
  <p id="imt-message" role="status" aria-live="polite"></p>
</div>
"""

CSS = """
.imt-auth{font-family:var(--st-font);color:var(--st-text-color);width:100%;max-width:360px;margin:0;padding:0 2px}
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
.imt-auth #imt-message{margin-top:8px;font-size:12px;line-height:1.35;white-space:pre-wrap;min-height:16px}
.imt-auth .identity{padding:10px;border:1px solid var(--st-border-color);border-radius:8px;background:var(--st-secondary-background-color);overflow-wrap:anywhere;font-size:13px;font-weight:600}
.imt-auth .logout{margin-top:9px}
.imt-auth #imt-recaptcha{margin-top:8px;transform-origin:top left}
@media(max-width:480px){.imt-auth{max-width:100%}.imt-auth h2{font-size:18px}}
"""

JS = r"""
export default function(component) {
  const { parentElement, data, setStateValue } = component;
  const $ = (selector) => parentElement.querySelector(selector);
  const emailTab = $("#imt-email-tab"), mobileTab = $("#imt-mobile-tab");
  const emailPanel = $("#imt-email-panel"), mobilePanel = $("#imt-mobile-panel");
  const loginView = $("#imt-login-view"), signedInView = $("#imt-signed-in-view");
  const message = $("#imt-message");
  const STORE_KEY = "__imt_passwordless_auth_v3";

  // Firebase app/auth persist across component rerenders. The CAPTCHA verifier does not.
  if (!window[STORE_KEY]) {
    window[STORE_KEY] = {
      app: null,
      auth: null,
      authModule: null,
      initializing: null,
      authUnsubscribe: null,
      emailBusy: false,
      mobileBusy: false
    };
  }
  const state = window[STORE_KEY];

  // These belong only to this mounted component instance.
  let verifier = null;
  let confirmation = null;
  let verifierNode = null;
  let disposed = false;

  function say(text, error = false) {
    if (!message || !message.isConnected || disposed) return;
    message.textContent = text;
    message.style.color = error ? "#d04444" : "var(--st-text-color)";
  }

  function setBusy(button, busy, label) {
    if (!button) return;
    button.disabled = busy;
    if (busy) {
      if (!button.dataset.oldText) button.dataset.oldText = button.textContent;
      button.textContent = label;
    } else {
      button.textContent = button.dataset.oldText || button.textContent;
    }
  }

  function showMethod(method) {
    const email = method === "email";
    emailPanel.hidden = !email;
    mobilePanel.hidden = email;
    emailTab.classList.toggle("active", email);
    mobileTab.classList.toggle("active", !email);
    say("");
  }

  function showSignedIn(user) {
    if (disposed) return;
    loginView.hidden = true;
    signedInView.hidden = false;
    $("#imt-identity").textContent =
      user.email || user.phoneNumber || "Verified subscriber";
  }

  function showLogin() {
    if (disposed) return;
    signedInView.hidden = true;
    loginView.hidden = false;
  }

  async function initFirebase() {
    if (state.auth) return;
    if (state.initializing) return state.initializing;

    state.initializing = (async () => {
      const appMod = await import(
        "https://www.gstatic.com/firebasejs/11.10.0/firebase-app.js"
      );
      const authMod = await import(
        "https://www.gstatic.com/firebasejs/11.10.0/firebase-auth.js"
      );

      state.app = appMod.getApps().length
        ? appMod.getApp()
        : appMod.initializeApp(data.firebaseConfig);
      state.authModule = authMod;
      state.auth = authMod.getAuth(state.app);
      state.auth.languageCode = "en";
      await authMod.setPersistence(
        state.auth,
        authMod.browserLocalPersistence
      );
    })();

    try {
      await state.initializing;
    } finally {
      state.initializing = null;
    }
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
    if (state.emailBusy) return;
    const email = $("#imt-email").value.trim().toLowerCase();
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
      return say("Enter a valid email address.", true);
    }

    const button = $("#imt-email-send");
    state.emailBusy = true;
    setBusy(button, true, "Sending OTP...");
    say("Sending OTP to your email...");

    try {
      const response = await fetch(data.apiBaseUrl + "/auth/email/send-otp", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({email})
      });
      const payload = await response.json().catch(() => ({}));
      if (!response.ok) {
        throw new Error(payload.detail || "Unable to send OTP. Please try again.");
      }
      $("#imt-email-otp-wrap").hidden = false;
      $("#imt-email").disabled = true;
      say("OTP sent. Check your inbox and spam folder. It expires in 5 minutes.");
      $("#imt-email-otp").focus();
    } catch (error) {
      say(error.message || "Email OTP request failed.", true);
    } finally {
      state.emailBusy = false;
      setBusy(button, false);
    }
  }

  async function verifyEmailOTP() {
    if (state.emailBusy) return;
    const email = $("#imt-email").value.trim().toLowerCase();
    const otp = $("#imt-email-otp").value.trim();
    if (!/^\d{6}$/.test(otp)) return say("Enter the 6-digit email OTP.", true);

    const button = $("#imt-email-verify");
    state.emailBusy = true;
    setBusy(button, true, "Verifying...");
    say("Verifying email OTP...");

    try {
      const response = await fetch(data.apiBaseUrl + "/auth/email/verify-otp", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({email, otp})
      });
      const payload = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(payload.detail || "OTP verification failed.");
      if (!payload.custom_token) {
        throw new Error("Secure login token was not returned by the server.");
      }

      await initFirebase();
      const credential = await state.authModule.signInWithCustomToken(
        state.auth,
        payload.custom_token
      );
      await publishLogin(credential.user, "email");
    } catch (error) {
      say(error.message || "Email verification failed.", true);
    } finally {
      state.emailBusy = false;
      setBusy(button, false);
    }
  }

  async function clearPhoneVerifier() {
    const oldVerifier = verifier;
    verifier = null;
    verifierNode = null;
    if (oldVerifier) {
      try {
        await oldVerifier.clear();
      } catch (error) {
        console.warn("reCAPTCHA cleanup warning:", error);
      }
    }
  }

  async function initPhoneRecaptcha() {
    await initFirebase();
    const host = $("#imt-recaptcha");
    if (!host || !host.isConnected || disposed) {
      throw new Error("Mobile verification area is not ready. Refresh and try again.");
    }

    // Reuse only if the verifier's original element is still in this component.
    if (
      verifier && verifierNode && verifierNode.isConnected &&
      verifierNode.parentElement === host
    ) {
      return verifier;
    }

    await clearPhoneVerifier();
    if (!host.isConnected || disposed) {
      throw new Error("The login panel was refreshed. Please try again.");
    }

    host.replaceChildren();
    const node = document.createElement("div");
    node.id = "imt-phone-recaptcha-widget";
    host.appendChild(node);
    verifierNode = node;

    const newVerifier = new state.authModule.RecaptchaVerifier(
      state.auth,
      node,
      {size: "normal"}
    );
    verifier = newVerifier;

    try {
      await newVerifier.render();
      if (disposed || !node.isConnected || node.parentElement !== host) {
        throw new Error("CAPTCHA was removed while loading. Refresh and try again.");
      }
      return newVerifier;
    } catch (error) {
      await clearPhoneVerifier();
      if (host.isConnected) host.replaceChildren();
      throw error;
    }
  }

  async function sendMobileOTP() {
    if (state.mobileBusy) return;
    const phone = $("#imt-phone").value.replace(/\D/g, "");
    if (!/^[6-9]\d{9}$/.test(phone)) {
      return say("Enter a valid 10-digit Indian mobile number.", true);
    }

    const button = $("#imt-mobile-send");
    state.mobileBusy = true;
    setBusy(button, true, "Preparing CAPTCHA...");
    say("Preparing mobile verification. Complete the CAPTCHA if requested.");

    try {
      const phoneVerifier = await initPhoneRecaptcha();
      if (disposed) return;
      setBusy(button, true, "Sending OTP...");
      confirmation = await state.authModule.signInWithPhoneNumber(
        state.auth,
        "+91" + phone,
        phoneVerifier
      );
      $("#imt-mobile-otp-wrap").hidden = false;
      $("#imt-phone").disabled = true;
      say("Mobile OTP sent. Enter the code received by SMS.");
      $("#imt-mobile-otp").focus();
    } catch (error) {
      console.error("Firebase phone OTP error:", error);
      say(error.message || "Unable to send mobile OTP. Check Firebase Phone Authentication settings.", true);
      confirmation = null;
      await clearPhoneVerifier();
      const host = $("#imt-recaptcha");
      if (host && host.isConnected) host.replaceChildren();
      $("#imt-phone").disabled = false;
    } finally {
      state.mobileBusy = false;
      setBusy(button, false);
    }
  }

  async function verifyMobileOTP() {
    if (!confirmation) return say("Request a mobile OTP first.", true);
    const code = $("#imt-mobile-otp").value.trim();
    if (!/^\d{6}$/.test(code)) return say("Enter the 6-digit mobile OTP.", true);

    const button = $("#imt-mobile-verify");
    setBusy(button, true, "Verifying...");
    say("Verifying mobile OTP...");
    try {
      const result = await confirmation.confirm(code);
      await publishLogin(result.user, "mobile");
    } catch (error) {
      console.error("Mobile OTP verification error:", error);
      say(error.message || "Incorrect or expired mobile OTP.", true);
    } finally {
      setBusy(button, false);
    }
  }

  async function logout() {
    const button = $("#imt-logout");
    setBusy(button, true, "Signing out...");
    try {
      await initFirebase();
      confirmation = null;
      await clearPhoneVerifier();
      await state.authModule.signOut(state.auth);
      setStateValue("auth", {signedOut: true});
      showLogin();
      say("You have been signed out.");
    } catch (error) {
      console.error("Firebase logout error:", error);
      say(error.message || "Unable to sign out. Please try again.", true);
    } finally {
      setBusy(button, false);
    }
  }

  emailTab.addEventListener("click", () => showMethod("email"));
  mobileTab.addEventListener("click", () => showMethod("mobile"));
  $("#imt-email-send").addEventListener("click", sendEmailOTP);
  $("#imt-email-verify").addEventListener("click", verifyEmailOTP);
  $("#imt-email-resend").addEventListener("click", sendEmailOTP);
  $("#imt-mobile-send").addEventListener("click", sendMobileOTP);
  $("#imt-mobile-verify").addEventListener("click", verifyMobileOTP);
  $("#imt-logout").addEventListener("click", logout);

  showMethod("email");

  // Replace any previous listener. Crucially, an initial signed-out event
  // does NOT publish state to Streamlit and therefore cannot force a rerun.
  initFirebase().then(() => {
    if (disposed) return;
    if (state.authUnsubscribe) state.authUnsubscribe();
    state.authUnsubscribe = state.authModule.onAuthStateChanged(
      state.auth,
      async (user) => {
        if (disposed) return;
        if (user) {
          try {
            const idToken = await user.getIdToken();
            if (disposed) return;
            setStateValue("auth", {
              idToken,
              uid: user.uid,
              email: user.email || null,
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
          // Do not call setStateValue for initial signed-out state.
        }
      }
    );
  }).catch((error) => {
    console.error("Firebase initialization failed:", error);
    say(error.message || "Unable to initialize secure login.", true);
  });

  // Streamlit component cleanup hook, when available.
  // If the component is removed, release its CAPTCHA resources.
  if (typeof component.setCleanup === "function") {
    component.setCleanup(() => {
      disposed = true;
      if (state.authUnsubscribe) {
        state.authUnsubscribe();
        state.authUnsubscribe = null;
      }
      const oldVerifier = verifier;
      verifier = null;
      verifierNode = null;
      if (oldVerifier) {
        try { oldVerifier.clear(); } catch (_) {}
      }
    });
  }
}
"""

login_component = st.components.v2.component(
    name="imt_passwordless_otp_login",
    html=HTML,
    css=CSS,
    js=JS,
)


def render_firebase_login():
    """Render passwordless login and restore Firebase's browser-persisted session."""
    result = login_component(
        data={
            "firebaseConfig": FIREBASE_CONFIG,
            "apiBaseUrl": PAYMENT_API_URL,
        },
default={"auth": None},
on_auth_change=lambda: None,
key="imt_passwordless_otp_login",
        width="stretch",
        height=410,
    )

    auth_data = getattr(result, "auth", None)
    if isinstance(auth_data, dict):
        if auth_data.get("signedOut"):
            st.session_state.pop("imt_firebase_auth", None)
            return None
        if auth_data.get("idToken") and auth_data.get("uid"):
            st.session_state["imt_firebase_auth"] = dict(auth_data)
            return dict(auth_data)

    # Keep the last server-side copy while Firebase restores the browser session.
    return st.session_state.get("imt_firebase_auth")


def logout_firebase_user():
    """
    Clear Streamlit-side auth data.

    Firebase browser sign-out is performed by the Logout control rendered
    inside the login component, so this function alone is not a browser sign-out.
    """
    st.session_state.pop("imt_firebase_auth", None)
