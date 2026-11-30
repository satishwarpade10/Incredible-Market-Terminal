
import streamlit as st

# =========================================================
# INCREDIBLE MARKET TERMINAL — FIREBASE PHONE OTP LOGIN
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

HTML = """
<div class="imt-login">
    <h2>Incredible Market Terminal</h2>
    <p class="subtitle">Sign in securely with your mobile number</p>

    <label for="imt-phone">Mobile number</label>

    <div class="phone-row">
        <span class="country-code">+91</span>
        <input
            id="imt-phone"
            type="tel"
            inputmode="numeric"
            maxlength="10"
            placeholder="10-digit mobile number"
            autocomplete="tel-national"
        >
    </div>

    <button id="imt-send" type="button">Send OTP</button>

    <div id="imt-otp-area" hidden>
        <label for="imt-otp">Enter OTP</label>
        <input
            id="imt-otp"
            type="text"
            inputmode="numeric"
            maxlength="6"
            placeholder="6-digit OTP"
            autocomplete="one-time-code"
        >
        <button id="imt-verify" type="button">Verify OTP</button>
    </div>

    <div id="imt-recaptcha"></div>
    <p id="imt-message" role="status"></p>
</div>
"""

CSS = """
.imt-login {
    font-family: var(--st-font);
    color: var(--st-text-color);
    max-width: 480px;
    margin: 0 auto;
}

.imt-login h2 {
    font-size: 24px;
    margin-bottom: 4px;
}

.imt-login .subtitle {
    opacity: .75;
    margin-top: 0;
    margin-bottom: 22px;
}

.imt-login label {
    display: block;
    font-weight: 600;
    margin: 14px 0 7px;
}

.imt-login .phone-row {
    display: flex;
    gap: 8px;
}

.imt-login .country-code {
    padding: 12px;
    border: 1px solid var(--st-border-color);
    border-radius: 8px;
    display: flex;
    align-items: center;
}

.imt-login input {
    box-sizing: border-box;
    width: 100%;
    min-width: 0;
    padding: 12px;
    border: 1px solid var(--st-border-color);
    border-radius: 8px;
    background: var(--st-background-color);
    color: var(--st-text-color);
    font-size: 16px;
}

.imt-login button {
    width: 100%;
    margin-top: 14px;
    padding: 12px;
    border: 0;
    border-radius: 8px;
    background: var(--st-primary-color);
    color: white;
    font-size: 16px;
    font-weight: 600;
    cursor: pointer;
}

.imt-login button:disabled {
    opacity: .55;
    cursor: not-allowed;
}

.imt-login #imt-message {
    margin-top: 14px;
    font-size: 14px;
    white-space: pre-wrap;
}

.imt-login #imt-recaptcha {
    margin-top: 10px;
}
"""

JS = r"""
export default function(component) {
    const { parentElement, data, setStateValue } = component;

    const phoneInput = parentElement.querySelector("#imt-phone");
    const otpInput = parentElement.querySelector("#imt-otp");
    const sendButton = parentElement.querySelector("#imt-send");
    const verifyButton = parentElement.querySelector("#imt-verify");
    const otpArea = parentElement.querySelector("#imt-otp-area");
    const message = parentElement.querySelector("#imt-message");

    // Keep Firebase and reCAPTCHA state outside the component DOM.
    // This prevents Streamlit reruns from removing the verifier.
    const STORE_KEY = "__imt_firebase_phone_auth_v2";

    if (!window[STORE_KEY]) {
        window[STORE_KEY] = {
            auth: null,
            modules: null,
            verifier: null,
            confirmation: null,
            container: null,
            initializing: null,
            sending: false
        };
    }

    const state = window[STORE_KEY];

    function showMessage(text, isError = false) {
        message.textContent = text;
        message.style.color = isError
            ? "#dc5555"
            : "var(--st-text-color)";
    }

    async function initializeFirebase() {
        if (state.auth && state.verifier) {
            return;
        }

        if (state.initializing) {
            await state.initializing;
            return;
        }

        state.initializing = (async () => {
            const appModule = await import(
                "https://www.gstatic.com/firebasejs/11.10.0/firebase-app.js"
            );

            const authModule = await import(
                "https://www.gstatic.com/firebasejs/11.10.0/firebase-auth.js"
            );

            const apps = appModule.getApps();

            const app = apps.length
                ? appModule.getApp()
                : appModule.initializeApp(data.firebaseConfig);

            state.auth = authModule.getAuth(app);
            state.auth.languageCode = "en";
            state.modules = authModule;

            // Create a persistent reCAPTCHA container on the page.
            if (!state.container || !state.container.isConnected) {
                state.container = document.createElement("div");
                state.container.id = "imt-persistent-recaptcha";
                state.container.style.position = "fixed";
                state.container.style.bottom = "0";
                state.container.style.left = "0";
                state.container.style.zIndex = "9999";
                document.body.appendChild(state.container);
            }

            if (!state.verifier) {
                state.verifier = new authModule.RecaptchaVerifier(
                    state.auth,
                    state.container,
                    {
                        size: "invisible"
                    }
                );

                await state.verifier.render();
            }
        })();

        try {
            await state.initializing;
        } finally {
            state.initializing = null;
        }
    }

    sendButton.addEventListener("click", async () => {
        if (state.sending) return;

        const phone = phoneInput.value.replace(/\D/g, "");

        if (!/^[6-9]\d{9}$/.test(phone)) {
            showMessage(
                "Enter a valid 10-digit Indian mobile number.",
                true
            );
            return;
        }

        state.sending = true;
        sendButton.disabled = true;
        showMessage("Preparing secure verification...");

        try {
            await initializeFirebase();

            state.confirmation =
                await state.modules.signInWithPhoneNumber(
                    state.auth,
                    "+91" + phone,
                    state.verifier
                );

            otpArea.hidden = false;
            phoneInput.disabled = true;
            sendButton.textContent = "OTP sent";

            showMessage(
                "OTP sent successfully. Please check your mobile phone."
            );

            otpInput.focus();

        } catch (error) {
            console.error("Firebase OTP error:", error);

            showMessage(
                error?.message || "Unable to send OTP. Please try again.",
                true
            );

            // Reset verifier safely for a fresh attempt.
            if (state.verifier) {
                try {
                    await state.verifier.clear();
                } catch (clearError) {
                    console.warn(
                        "reCAPTCHA cleanup warning:",
                        clearError
                    );
                }
            }

            state.verifier = null;
            state.confirmation = null;

            if (state.container) {
                state.container.innerHTML = "";
            }

            phoneInput.disabled = false;
            sendButton.textContent = "Send OTP";

        } finally {
            state.sending = false;
            sendButton.disabled = false;
        }
    });

    verifyButton.addEventListener("click", async () => {
        const code = otpInput.value.trim();

        if (!state.confirmation) {
            showMessage("Please request an OTP first.", true);
            return;
        }

        if (!/^\d{6}$/.test(code)) {
            showMessage("Enter the 6-digit OTP.", true);
            return;
        }

        verifyButton.disabled = true;
        showMessage("Verifying OTP...");

        try {
            const credential = await state.confirmation.confirm(code);

            const idToken = await credential.user.getIdToken(true);

            // Pass the verified Firebase token to Streamlit.
            setStateValue("auth", {
                idToken: idToken,
                uid: credential.user.uid,
                phoneNumber: credential.user.phoneNumber
            });

            showMessage("Mobile number verified successfully.");

        } catch (error) {
            console.error("OTP verification error:", error);

            showMessage(
                error?.message ||
                "Incorrect or expired OTP. Please try again.",
                true
            );

        } finally {
            verifyButton.disabled = false;
        }
    });

    // Intentionally do not clear the Firebase verifier here.
    // Streamlit reruns must not destroy the reCAPTCHA container.
}
"""

# =========================================================
# STREAMLIT COMPONENT
# =========================================================

login_component = st.components.v2.component(
    name="imt_firebase_phone_login",
    html=HTML,
    css=CSS,
    js=JS,
)


def render_firebase_login():
    result = login_component(
        data={"firebaseConfig": FIREBASE_CONFIG},
        default={"auth": None},
        on_auth_change=lambda: None,
        key="imt_firebase_phone_login",
        width="stretch",
        height=440,
    )

    if result.auth:
        auth_data = result.auth

        st.session_state["imt_firebase_auth"] = auth_data

        st.success("Mobile number verified successfully.")

        return auth_data

    return None

# =========================================================
# ADD EMAIL + PASSWORD LOGIN
# Existing Mobile OTP login remains unchanged.
# =========================================================

EMAIL_HTML = """
<div class="imt-login">
    <h2>Email ID + Password Login</h2>
    <label>Email address</label>
    <input id="imt-email" type="email" placeholder="Enter email">
    <label>Password</label>
    <input id="imt-password" type="password" placeholder="Minimum 6 characters">
    <button id="imt-signin">Sign In</button>
    <button id="imt-signup">Create Account</button>
    <button id="imt-reset">Forgot Password?</button>
    <p id="imt-email-message"></p>
</div>
"""

EMAIL_JS = r"""
export default function(component) {
    const {parentElement, data, setStateValue} = component;
    const email = parentElement.querySelector("#imt-email");
    const password = parentElement.querySelector("#imt-password");
    const message = parentElement.querySelector("#imt-email-message");

    let auth, authModule, busy = false;

    async function initialize() {
        if (auth) return;
        const appModule = await import(
            "https://www.gstatic.com/firebasejs/11.10.0/firebase-app.js"
        );
        authModule = await import(
            "https://www.gstatic.com/firebasejs/11.10.0/firebase-auth.js"
        );
        const app = appModule.getApps().length
            ? appModule.getApp()
            : appModule.initializeApp(data.firebaseConfig);
        auth = authModule.getAuth(app);
    }

    function show(text, error=false) {
        message.textContent = text;
        message.style.color = error ? "#dc5555" : "inherit";
    }

    async function login(mode) {
        if (busy) return;
        const e = email.value.trim();
        const p = password.value;

        if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(e)) {
            show("Enter a valid email address.", true);
            return;
        }
        if (p.length < 6) {
            show("Password must have at least 6 characters.", true);
            return;
        }

        busy = true;
        show("Please wait...");
        try {
            await initialize();
            const result = mode === "signup"
                ? await authModule.createUserWithEmailAndPassword(auth,e,p)
                : await authModule.signInWithEmailAndPassword(auth,e,p);

            const user = result.user;
            const idToken = await user.getIdToken(true);

            setStateValue("auth", {
                idToken: idToken,
                uid: user.uid,
                email: user.email
            });

            show(mode === "signup"
                ? "Account created successfully."
                : "Login successful.");
        } catch (error) {
            const messages = {
                "auth/email-already-in-use": "Email already registered. Please sign in.",
                "auth/invalid-credential": "Incorrect email or password.",
                "auth/user-not-found": "Account not found. Create an account first.",
                "auth/weak-password": "Use a stronger password.",
                "auth/operation-not-allowed": "Enable Email/Password in Firebase settings."
            };
            show(messages[error.code] || error.message, true);
        } finally {
            busy = false;
        }
    }

    parentElement.querySelector("#imt-signin")
        .addEventListener("click", () => login("signin"));

    parentElement.querySelector("#imt-signup")
        .addEventListener("click", () => login("signup"));

    parentElement.querySelector("#imt-reset")
        .addEventListener("click", async () => {
            const e = email.value.trim();
            if (!e) {
                show("Enter your email address first.", true);
                return;
            }
            try {
                await initialize();
                await authModule.sendPasswordResetEmail(auth,e);
                show("Password reset email sent. Check your inbox.");
            } catch(error) {
                show(error.message, true);
            }
        });
}
"""

email_login_component = st.components.v2.component(
    name="imt_firebase_email_login",
    html=EMAIL_HTML,
    css=CSS,
    js=EMAIL_JS,
)


# Override the login renderer to show BOTH methods.
def render_firebase_login():

    st.markdown("### Mobile OTP Login")

    phone_result = login_component(
        data={"firebaseConfig": FIREBASE_CONFIG},
        default={"auth": None},
        on_auth_change=lambda: None,
        key="imt_firebase_phone_login",
        width="stretch",
        height=440,
    )

    st.divider()
    st.markdown("### Email ID + Password Login")

    email_result = email_login_component(
        data={"firebaseConfig": FIREBASE_CONFIG},
        default={"auth": None},
        on_auth_change=lambda: None,
        key="imt_firebase_email_login",
        width="stretch",
        height=440,
    )

    auth_data = phone_result.auth or email_result.auth

    if auth_data:
        st.session_state["imt_firebase_auth"] = auth_data
        st.success("Login successful.")
        return auth_data

    return None
