"""
Health Companion — bilingual (English / Arabic), right-to-left aware chat UI.

Signs in with Cognito, then streams replies from the deployed AgentCore Runtime.
The signed-in user's email prefix is the memory actor_id; the demo patient is
chosen in the sidebar.

Run locally:
    pip install -r requirements.txt
    streamlit run app.py --server.port 8501
"""

from __future__ import annotations

import json
import os
import uuid

import boto3
import streamlit as st

REGION = os.environ.get("AWS_REGION", "us-west-2")
STACK = os.environ.get("AGENTCORE_STACK", "AgentCore-HealthCompanion-default")

STRINGS = {
    "en": {
        "title": "Health Companion",
        "tagline": "Symptom guidance, the right doctor, and a booked appointment — never a diagnosis.",
        "welcome": "Hello. Tell me what you're feeling, or share a reading like \"my blood pressure was 152 over 94\".",
        "input": "Describe your symptoms",
        "signin": "Sign in",
        "email": "Email",
        "password": "Password",
        "new_password": "Choose a new password",
        "set_password": "Set password",
        "signing_in": "Signing in…",
        "logout": "Sign out",
        "patient": "Patient",
        "emergency": "Emergency? Call 998",
        "thinking": "Checking the guidelines…",
        "voice": "Voice input",
        "voice_hint": "Tap the mic, speak, tap again to stop. Works in Chrome or Edge.",
        "voice_unavailable": "Voice input needs the streamlit-mic-recorder package. Type your message instead.",
        "use_voice": "Use this",
    },
    "ar": {
        "title": "رفيق الصحة",
        "tagline": "إرشاد حول الأعراض، والطبيب المناسب، وحجز الموعد — دون أي تشخيص.",
        "welcome": "مرحباً. صِف لي ما تشعر به، أو شارك قراءة مثل «ضغطي كان 152 على 94».",
        "input": "صِف أعراضك",
        "signin": "تسجيل الدخول",
        "email": "البريد الإلكتروني",
        "password": "كلمة المرور",
        "new_password": "اختر كلمة مرور جديدة",
        "set_password": "حفظ كلمة المرور",
        "signing_in": "جارٍ تسجيل الدخول…",
        "logout": "تسجيل الخروج",
        "patient": "المريض",
        "emergency": "حالة طارئة؟ اتصل بالرقم 998",
        "thinking": "جارٍ مراجعة الإرشادات…",
        "voice": "الإدخال الصوتي",
        "voice_hint": "اضغط الميكروفون، تحدّث، ثم اضغط للإيقاف. يعمل في Chrome أو Edge.",
        "voice_unavailable": "الإدخال الصوتي يحتاج حزمة streamlit-mic-recorder. اكتب رسالتك بدلاً من ذلك.",
        "use_voice": "استخدم هذا",
    },
}

SPEECH_LANG = {"en": "en-US", "ar": "ar-AE"}

PATIENTS = {
    "PAT-01": "Aisha Rahman — عائشة رحمن (hypertension, PlanA, ar)",
    "PAT-02": "David Chen (type-2 diabetes, PlanB, en)",
    "PAT-03": "Omar Haddad — عمر حداد (no history, PlanA, ar)",
}


# --------------------------------------------------------------------------- #
# Cached resources — created once per server, reused across every rerun so the
# login screen and each keystroke do not rebuild boto3 clients or re-read files.
# --------------------------------------------------------------------------- #

@st.cache_resource(show_spinner=False)
def cognito_client():
    return boto3.client("cognito-idp", region_name=REGION)


@st.cache_resource(show_spinner=False)
def agentcore_client():
    return boto3.client("bedrock-agentcore", region_name=REGION)


@st.cache_data(show_spinner=False)
def load_config() -> dict:
    """Cognito + runtime config from cognito_config.json or env. Cached for the session."""
    config: dict = {}
    path = os.environ.get("COGNITO_CONFIG", os.path.join(os.path.dirname(__file__), "cognito_config.json"))
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as handle:
            config = json.load(handle)
    config.setdefault("client_id", os.environ.get("COGNITO_CLIENT_ID", ""))
    # Prefer an explicit runtime_arn in the config/env; only touch CloudFormation
    # as a last resort (it is slow and needs extra permissions).
    config["runtime_arn"] = config.get("runtime_arn") or os.environ.get("AGENT_RUNTIME_ARN") or _runtime_arn_from_stack()
    return config


@st.cache_data(show_spinner=False)
def _runtime_arn_from_stack() -> str:
    try:
        cfn = boto3.client("cloudformation", region_name=REGION)
        for o in cfn.describe_stacks(StackName=STACK)["Stacks"][0]["Outputs"]:
            if "RuntimeArn" in o["OutputKey"]:
                return o["OutputValue"]
    except Exception:  # noqa: BLE001 - config/env is the normal path
        pass
    return ""


# --------------------------------------------------------------------------- #
# Styling
# --------------------------------------------------------------------------- #

@st.cache_data(show_spinner=False)
def _base_css() -> str:
    # Static chrome-hiding + width. Cached so the string is built once.
    return (
        "#MainMenu, header[data-testid='stHeader'], footer { visibility: hidden; height: 0; }"
        " .block-container { max-width: 60rem; }"
    )


def apply_direction(lang: str) -> None:
    css = _base_css()
    if lang == "ar":
        css += " .stApp { direction: rtl; text-align: right; }"
    st.markdown(f"<style>{css}</style>", unsafe_allow_html=True)


# --------------------------------------------------------------------------- #
# Auth
# --------------------------------------------------------------------------- #

def _finish_sign_in(resp: dict, email: str) -> None:
    st.session_state["token"] = resp.get("AuthenticationResult", {}).get("IdToken")
    st.session_state["actor_id"] = email.split("@")[0]
    st.session_state["session_id"] = uuid.uuid4().hex.ljust(33, "0")  # runtime needs ≥33 chars
    st.session_state.pop("challenge", None)


def sign_in(config: dict, email: str, password: str) -> bool:
    try:
        resp = cognito_client().initiate_auth(
            ClientId=config["client_id"],
            AuthFlow="USER_PASSWORD_AUTH",
            AuthParameters={"USERNAME": email, "PASSWORD": password},
        )
    except Exception as exc:  # noqa: BLE001
        st.error(str(exc))
        return False
    if resp.get("ChallengeName") == "NEW_PASSWORD_REQUIRED":
        st.session_state["challenge"] = {"session": resp["Session"], "email": email}
        return False
    _finish_sign_in(resp, email)
    return True


def complete_new_password(config: dict, new_password: str) -> bool:
    ch = st.session_state["challenge"]
    try:
        resp = cognito_client().respond_to_auth_challenge(
            ClientId=config["client_id"],
            ChallengeName="NEW_PASSWORD_REQUIRED",
            Session=ch["session"],
            ChallengeResponses={"USERNAME": ch["email"], "NEW_PASSWORD": new_password},
        )
    except Exception as exc:  # noqa: BLE001
        st.error(str(exc))
        return False
    _finish_sign_in(resp, ch["email"])
    return True


# --------------------------------------------------------------------------- #
# Agent
# --------------------------------------------------------------------------- #

def stream_agent(config: dict, prompt: str, lang: str, patient_id: str):
    """Yield text chunks from the deployed AgentCore Runtime (SSE)."""
    payload = {"prompt": prompt, "language": lang, "patient_id": patient_id,
               "actor_id": st.session_state["actor_id"]}
    resp = agentcore_client().invoke_agent_runtime(
        agentRuntimeArn=config["runtime_arn"],
        runtimeSessionId=st.session_state["session_id"],
        payload=json.dumps(payload).encode("utf-8"),
        contentType="application/json",
        accept="text/event-stream",
    )
    for raw in resp["response"].iter_lines():
        line = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw
        if not line.startswith("data:"):
            continue
        try:
            event = json.loads(line[5:].strip())
        except json.JSONDecodeError:
            continue
        delta = event.get("event", {}).get("contentBlockDelta", {}).get("delta", {})
        if "text" in delta:
            yield delta["text"]


def voice_input(lang: str, text: dict) -> str | None:
    """Optional microphone input, rendered in a stable sidebar slot.

    The transcript is shown with a confirm button rather than sent automatically,
    so a misheard phrase never fires a request on its own. Returns a prompt only
    when the user presses "Use this".
    """
    try:
        from streamlit_mic_recorder import speech_to_text
    except ImportError:
        st.sidebar.info(text["voice_unavailable"])
        return None

    st.sidebar.markdown("**" + text["voice"] + "**")
    transcript = speech_to_text(
        language=SPEECH_LANG[lang], start_prompt="🎤", stop_prompt="⏹",
        use_container_width=True, key="voice",
    )
    st.sidebar.caption(text["voice_hint"])
    if transcript:
        st.sidebar.write("📝 " + transcript)
        if st.sidebar.button(text["use_voice"], use_container_width=True, key="use_voice"):
            return transcript
    return None


# --------------------------------------------------------------------------- #
# App
# --------------------------------------------------------------------------- #

def render_login(config: dict, text: dict) -> None:
    if "challenge" in st.session_state:
        st.subheader(text["new_password"])
        new_pw = st.text_input(text["new_password"], type="password")
        if st.button(text["set_password"]) and new_pw:
            with st.spinner(text["signing_in"]):
                ok = complete_new_password(config, new_pw)
            if ok:
                st.rerun()
        return

    st.subheader(text["signin"])
    with st.form("login", clear_on_submit=False):
        email = st.text_input(text["email"])
        password = st.text_input(text["password"], type="password")
        submitted = st.form_submit_button(text["signin"], use_container_width=True)
    if submitted and email and password:
        with st.spinner(text["signing_in"]):
            ok = sign_in(config, email, password)
        if ok or "challenge" in st.session_state:
            st.rerun()


def main() -> None:
    st.set_page_config(page_title="Health Companion · رفيق الصحة", page_icon="🩺", layout="centered")
    config = load_config()
    default_lang = 1 if st.query_params.get("lang") == "ar" else 0  # ?lang=ar opens in Arabic
    lang = st.sidebar.selectbox("Language / اللغة", ["en", "ar"], index=default_lang,
                                format_func=lambda v: {"en": "English", "ar": "العربية"}[v])
    apply_direction(lang)
    text = STRINGS[lang]

    st.title("🩺 " + text["title"])
    st.caption(text["tagline"])
    st.sidebar.error("🚨 " + text["emergency"])

    # --- not signed in ---
    if "token" not in st.session_state:
        render_login(config, text)
        return

    # --- signed in ---
    patient_id = st.sidebar.selectbox(text["patient"], list(PATIENTS), format_func=lambda p: f"{p} · {PATIENTS[p]}")
    st.sidebar.divider()
    spoken = voice_input(lang, text)
    st.sidebar.divider()
    st.sidebar.caption(f"actor: {st.session_state['actor_id']} · session: {st.session_state['session_id'][:8]}…")
    if st.sidebar.button(text["logout"], use_container_width=True):
        st.session_state.clear()
        st.rerun()

    if not config.get("runtime_arn"):
        st.warning("No runtime ARN found — set runtime_arn in cognito_config.json or AGENT_RUNTIME_ARN.")

    if "history" not in st.session_state:
        st.session_state["history"] = [("assistant", text["welcome"])]
    for role, message in st.session_state["history"]:
        with st.chat_message(role):
            st.markdown(message)

    prompt = st.chat_input(text["input"]) or spoken
    if prompt:
        st.session_state["history"].append(("user", prompt))
        with st.chat_message("user"):
            st.markdown(prompt)
        with st.chat_message("assistant"):
            with st.spinner(text["thinking"]):
                reply = st.write_stream(stream_agent(config, prompt, lang, patient_id))
        final = reply if isinstance(reply, str) else "".join(reply)
        st.session_state["history"].append(("assistant", final))


if __name__ == "__main__":
    main()
