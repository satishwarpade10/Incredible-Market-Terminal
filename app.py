import json
import os
from pathlib import Path

import requests
import streamlit as st

from firebase_login import render_firebase_login, logout_firebase_user

st.set_page_config(
    page_title="Incredible Learning Academy",
    page_icon="🎓",
    layout="wide",
    initial_sidebar_state="collapsed",
)

API_BASE = os.getenv("PAYMENT_API_URL", "https://imt-payment-api.onrender.com").rstrip("/")
CATEGORIES = [
    "Competitive Exams",
    "Quantitative Aptitude",
    "HR Management",
    "Business Management",
    "Computer Skills",
    "Technical Education",
    "Skill Development",
    "Other Courses",
]

st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;600;700;800&family=Manrope:wght@500;600;700;800&display=swap');
:root{--ink:#14213d;--muted:#64748b;--brand:#176b52;--brand2:#0f513f;--paper:#f5f8f7}
html,body,[class*="css"]{font-family:'DM Sans',sans-serif}
.stApp{background:linear-gradient(180deg,#f7fbf9 0%,#ffffff 42%)}
.block-container{max-width:1240px;padding-top:1.4rem;padding-bottom:3rem}
.ila-top{display:flex;align-items:center;justify-content:space-between;gap:18px;padding:8px 2px 22px;border-bottom:1px solid #e5eeea}
.ila-brand{display:flex;align-items:center;gap:12px;color:var(--ink);font-family:Manrope,sans-serif;font-weight:800;font-size:20px}
.ila-mark{width:46px;height:46px;border-radius:14px;background:linear-gradient(145deg,#1a8061,#104c3b);display:grid;place-items:center;color:#fff;font-size:23px;box-shadow:0 8px 20px #145b4626}
.ila-kicker{font-size:11px;letter-spacing:2px;color:#16805c;font-weight:800;text-transform:uppercase}
.ila-hero{margin:28px 0 24px;padding:40px 42px;border-radius:25px;background:radial-gradient(circle at 85% 15%,#367f6a 0%,transparent 32%),linear-gradient(115deg,#102d28,#174f41 62%,#1b6b53);color:#fff;box-shadow:0 18px 45px #0f513f24}
.ila-hero h1{font-family:Manrope,sans-serif;font-size:clamp(30px,4.2vw,48px);line-height:1.12;margin:10px 0 12px;color:#fff;font-weight:800}
.ila-hero p{font-size:16px;color:#e0eee8;max-width:650px;line-height:1.7;margin:0}
.ila-pill{display:inline-block;padding:7px 12px;border-radius:999px;background:#ffffff1c;border:1px solid #ffffff38;font-size:11px;font-weight:800;letter-spacing:1px}
.ila-section{font-family:Manrope,sans-serif;font-size:24px;font-weight:800;color:var(--ink);margin:20px 0 5px}
.ila-sub{color:var(--muted);font-size:14px;margin-bottom:18px}
.ila-card{height:100%;padding:20px;border:1px solid #e4ece8;border-radius:18px;background:#fff;box-shadow:0 6px 22px #153b2b08}
.ila-icon{font-size:25px;margin-bottom:12px}
.ila-card h3{font-family:Manrope,sans-serif;font-size:17px;color:var(--ink);margin:0 0 7px}
.ila-card p{font-size:13px;color:var(--muted);line-height:1.55;min-height:40px}
.ila-tag{font-size:11px;color:#176b52;font-weight:800;background:#eaf5f0;border-radius:99px;padding:5px 9px;display:inline-block}
.ila-note{padding:14px 16px;border:1px solid #e6eee9;background:#f7faf8;border-radius:13px;color:#53645d;font-size:13px}
.ila-footer{margin-top:42px;padding-top:18px;border-top:1px solid #e5eeea;color:#7b8983;font-size:12px;text-align:center}
div[data-testid="stButton"]>button{border-radius:10px;font-weight:700}
@media(max-width:700px){.ila-hero{padding:27px 22px}.ila-brand{font-size:16px}.block-container{padding-left:1rem;padding-right:1rem}}
</style>
""", unsafe_allow_html=True)

st.markdown("""
<div class="ila-top">
  <div class="ila-brand"><div class="ila-mark">✦</div><div>INCREDIBLE<br>LEARNING ACADEMY</div></div>
  <div style="text-align:right"><div class="ila-kicker">Learn · Practice · Grow</div><div style="font-size:12px;color:#64748b">A learning space for every ambition</div></div>
</div>
<div class="ila-hero">
  <span class="ila-pill">YOUR NEXT CHAPTER STARTS HERE</span>
  <h1>Build skills.<br>Unlock your potential.</h1>
  <p>Explore structured learning across competitive exams, management, technology and skill development. Learn at your pace with a clear path from fundamentals to practice.</p>
</div>
""", unsafe_allow_html=True)

def get_auth():
    auth_data = render_firebase_login()
    if auth_data and isinstance(auth_data, dict):
        return auth_data
    saved = st.session_state.get("imt_firebase_auth")
    return saved if isinstance(saved, dict) else None

def api_headers(auth):
    token = (auth or {}).get("idToken") or (auth or {}).get("id_token")
    return {"Authorization": f"Bearer {token}"} if token else {}

def api_get_courses(auth=None):
    try:
        response = requests.get(f"{API_BASE}/academy/courses", headers=api_headers(auth), timeout=15)
        if response.ok:
            data = response.json()
            return data if isinstance(data, list) else data.get("courses", [])
        st.warning(f"Course catalogue could not be loaded ({response.status_code}).")
    except requests.RequestException:
        st.info("Course catalogue service is temporarily unavailable. Please refresh in a moment.")
    return []

def api_save_course(auth, payload):
    try:
        response = requests.post(
            f"{API_BASE}/academy/courses",
            headers={**api_headers(auth), "Content-Type": "application/json"},
            json=payload, timeout=20,
        )
        if response.ok:
            st.success("Course saved successfully.")
            st.rerun()
        else:
            st.error(f"Could not save course: {response.text[:300]}")
    except requests.RequestException as exc:
        st.error(f"Course service unavailable: {exc}")

def api_delete_course(auth, course_id):
    try:
        response = requests.delete(
            f"{API_BASE}/academy/courses/{course_id}",
            headers=api_headers(auth), timeout=15,
        )
        if response.ok:
            st.success("Course deleted.")
            st.rerun()
        else:
            st.error(f"Could not delete course: {response.text[:250]}")
    except requests.RequestException as exc:
        st.error(f"Course service unavailable: {exc}")

def render_course_content(course, auth):
    st.markdown(f"### {course.get('title','Untitled course')}")
    st.write(course.get("description", "Course description will be added soon."))
    syllabus = course.get("syllabus", [])
    if syllabus:
        st.markdown("**Course outline**")
        for item in syllabus:
            st.markdown(f"- {item}")
    lessons = course.get("lessons", [])
    if lessons:
        st.markdown("**Learning resources**")
        for idx, lesson in enumerate(lessons, 1):
            st.markdown(f"**{idx}. {lesson.get('title','Lesson')}**")
            if lesson.get("video_url"):
                st.video(lesson["video_url"])
            if lesson.get("resource_url"):
                st.markdown(f"[Open lesson material]({lesson['resource_url']})")
    else:
        st.info("Lessons and learning materials for this course are being prepared. Please check back soon.")

auth = get_auth()
if auth:
    identity = auth.get("email") or auth.get("phoneNumber") or "Signed-in student"
    st.success(f"Signed in: {identity}")
    if st.button("Sign out", key="ila_signout"):
        logout_firebase_user()
        st.rerun()
else:
    st.markdown('<div class="ila-note">Sign in with your email or mobile number to access your student learning area. You can browse the course catalogue without signing in.</div>', unsafe_allow_html=True)

courses = api_get_courses(auth)
active_courses = [c for c in courses if c.get("active", True)]
categories = sorted(set(CATEGORIES + [c.get("category","Other Courses") for c in active_courses]))
st.markdown('<div class="ila-section">Explore learning categories</div><div class="ila-sub">Choose a subject area to discover available courses.</div>', unsafe_allow_html=True)

category_icons = {
    "Competitive Exams":"🎯","Quantitative Aptitude":"📐","HR Management":"👥",
    "Business Management":"📊","Computer Skills":"💻","Technical Education":"⚙️",
    "Skill Development":"🧰","Other Courses":"📚",
}
category_descriptions = {
    "Competitive Exams":"Exam-focused preparation, concepts and practice.",
    "Quantitative Aptitude":"Numerical ability, reasoning and problem-solving.",
    "HR Management":"People management, HR processes and workplace skills.",
    "Business Management":"Management principles, operations and leadership.",
    "Computer Skills":"Digital literacy, productivity and practical IT skills.",
    "Technical Education":"Technical concepts and applied learning.",
    "Skill Development":"Job-oriented skills and vocational learning.",
    "Other Courses":"Additional learning paths and specialist subjects.",
}
cols = st.columns(4)
for i, category in enumerate(categories):
    with cols[i % 4]:
        st.markdown(f"""<div class="ila-card"><div class="ila-icon">{category_icons.get(category,'📚')}</div><h3>{category}</h3><p>{category_descriptions.get(category,'Explore courses in this subject area.')}</p><span class="ila-tag">{sum(1 for c in active_courses if c.get('category')==category)} COURSES</span></div>""", unsafe_allow_html=True)

st.markdown('<div class="ila-section">Course catalogue</div><div class="ila-sub">Course details and learning materials are published by the academy administrator.</div>', unsafe_allow_html=True)
filter_col, search_col = st.columns([1, 2])
with filter_col:
    selected_category = st.selectbox("Category", ["All categories"] + categories)
with search_col:
    search_text = st.text_input("Search courses", placeholder="Search by course title or topic")
filtered = active_courses
if selected_category != "All categories":
    filtered = [c for c in filtered if c.get("category") == selected_category]
if search_text.strip():
    q = search_text.strip().lower()
    filtered = [c for c in filtered if q in (c.get("title","") + " " + c.get("description","")).lower()]

if not filtered:
    st.info("The course catalogue is ready. Courses will appear here when the academy administrator publishes them.")
else:
    for start in range(0, len(filtered), 3):
        row = st.columns(3)
        for col, course in zip(row, filtered[start:start+3]):
            with col:
                st.markdown(f"""<div class="ila-card"><div class="ila-kicker">{course.get('category','COURSE')}</div><h3 style="margin-top:10px">{course.get('title','Untitled course')}</h3><p>{course.get('description','Course details coming soon.')}</p><span class="ila-tag">{'PUBLISHED' if course.get('active',True) else 'DRAFT'}</span></div>""", unsafe_allow_html=True)
                if st.button("View course", key=f"view_{course.get('id',course.get('title'))}", use_container_width=True):
                    st.session_state["ila_selected_course"] = course.get("id")
                    st.rerun()

selected_id = st.session_state.get("ila_selected_course")
if selected_id:
    selected_course = next((c for c in courses if c.get("id") == selected_id), None)
    if selected_course:
        st.divider()
        if st.button("← Back to catalogue"):
            st.session_state.pop("ila_selected_course", None)
            st.rerun()
        if auth:
            try:
                detail_resp = requests.get(
                    f"{API_BASE}/academy/courses/{selected_id}",
                    headers=api_headers(auth), timeout=15,
                )
                if detail_resp.ok:
                    render_course_content(detail_resp.json(), auth)
                else:
                    st.error("Unable to open this course. Please sign in again or contact the academy administrator.")
            except requests.RequestException:
                st.error("Course materials are temporarily unavailable. Please try again.")
        else:
            st.warning("Please sign in to access course lessons and learning resources.")

st.markdown('<div class="ila-section">Membership plans</div><div class="ila-sub">Monthly and yearly learning memberships are planned.</div>', unsafe_allow_html=True)
plan1, plan2 = st.columns(2)
with plan1:
    st.markdown('<div class="ila-card"><div class="ila-kicker">FLEXIBLE LEARNING</div><h3 style="font-size:22px;margin-top:10px">Monthly Membership</h3><p>Access eligible courses with a monthly learning membership.</p><span class="ila-tag">ENROLMENT TEMPORARILY PAUSED</span></div>', unsafe_allow_html=True)
with plan2:
    st.markdown('<div class="ila-card"><div class="ila-kicker">BEST FOR LONG-TERM LEARNING</div><h3 style="font-size:22px;margin-top:10px">Yearly Membership</h3><p>Plan your learning journey with a yearly membership.</p><span class="ila-tag">ENROLMENT TEMPORARILY PAUSED</span></div>', unsafe_allow_html=True)
st.caption("Online enrolment and subscription payments will be enabled only after the payment provider approves this education service. No payment is currently collected on this website.")

# Admin tools are shown only after the backend confirms the Firebase account is the configured administrator.
is_admin = False
if auth and api_headers(auth):
    try:
        role = requests.get(f"{API_BASE}/subscription-status", headers=api_headers(auth), timeout=10)
        if role.ok:
            is_admin = role.json().get("is_admin") is True
    except requests.RequestException:
        pass

if is_admin:
    st.divider()
    st.markdown('<div class="ila-section">Academy administration</div><div class="ila-sub">Publish course information and learning resources.</div>', unsafe_allow_html=True)
    with st.expander("Add a course", expanded=False):
        with st.form("ila_add_course", clear_on_submit=True):
            title = st.text_input("Course title")
            category = st.selectbox("Course category", categories)
            description = st.text_area("Course description")
            syllabus_text = st.text_area("Syllabus / topics (one topic per line)")
            lessons_text = st.text_area("Lessons (one per line; format: Lesson title | video URL | PDF/resource URL)")
            active = st.checkbox("Publish course immediately", value=True)
            submitted = st.form_submit_button("Save course", type="primary")
            if submitted:
                if not title.strip() or not description.strip():
                    st.error("Enter at least a course title and description.")
                else:
                    lessons = []
                    for line in lessons_text.splitlines():
                        parts = [p.strip() for p in line.split("|")]
                        if parts and parts[0]:
                            lessons.append({
                                "title": parts[0],
                                "video_url": parts[1] if len(parts)>1 else "",
                                "resource_url": parts[2] if len(parts)>2 else "",
                            })
                    api_save_course(auth, {
                        "title": title.strip(),
                        "category": category,
                        "description": description.strip(),
                        "syllabus": [x.strip() for x in syllabus_text.splitlines() if x.strip()],
                        "lessons": lessons,
                        "active": active,
                    })
    with st.expander("Existing courses"):
        if courses:
            for course in courses:
                left, right = st.columns([4, 1])
                with left:
                    st.write(f"**{course.get('title')}** · {course.get('category')} · {'Published' if course.get('active',True) else 'Draft'}")
                with right:
                    if st.button("Delete", key=f"delete_{course.get('id')}", type="secondary"):
                        api_delete_course(auth, course.get("id"))
        else:
            st.caption("No courses have been created yet.")

st.markdown('<div class="ila-footer">© Incredible Learning Academy · Learn with purpose. Grow with confidence.</div>', unsafe_allow_html=True)
