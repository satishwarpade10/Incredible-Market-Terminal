from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo
from typing import Any

import json
import requests
import streamlit as st
import streamlit.components.v1 as components
from firebase_login import render_firebase_login, logout_firebase_user

# -----------------------------------------------------------------------------
# Incredible Learning Academy — FRONT-END ONLY EDITION
# Firebase authentication and the existing payment API are intentionally kept.
# The existing Firebase login and subscription refresh workflow are retained.
# Razorpay Checkout is launched from this approved website origin; Render remains
# responsible for order creation, verification and Firebase entitlement updates.
# -----------------------------------------------------------------------------

API_BASE = "https://imt-payment-api.onrender.com"
IST = ZoneInfo("Asia/Kolkata")

st.set_page_config(
    page_title="Incredible Learning Academy",
    page_icon="🎓",
    layout="wide",
    initial_sidebar_state="expanded",
)

# Clean education-first design; no IMT logo, ticker, chart, or market branding.
st.markdown(r"""
<style>
:root { --ink:#14213d; --muted:#64748b; --green:#087f5b; --line:#e2e8f0; }
.block-container {max-width: 1440px; padding-top: 1.4rem; padding-bottom: 3rem;}
.ila-hero {background:linear-gradient(120deg,#102a43 0%,#155e75 52%,#0f766e 100%);
 border-radius:22px;padding:28px 30px;color:#fff;box-shadow:0 14px 36px rgba(15,42,67,.16);}
.ila-brand {display:flex;align-items:center;gap:16px;}
.ila-mark {width:64px;height:64px;border-radius:18px;background:rgba(255,255,255,.15);
 display:flex;align-items:center;justify-content:center;font-size:36px;border:1px solid rgba(255,255,255,.25);}
.ila-kicker {font-size:11px;letter-spacing:2px;font-weight:800;color:#b9f3df;text-transform:uppercase;}
.ila-title {font-size:clamp(25px,4vw,38px);font-weight:850;line-height:1.15;margin:5px 0 7px;color:white;}
.ila-sub {font-size:15px;color:#e0f2fe;max-width:850px;line-height:1.55;}
.ila-meta {display:flex;gap:10px;flex-wrap:wrap;margin-top:18px;}
.ila-pill {border:1px solid rgba(255,255,255,.25);background:rgba(255,255,255,.10);border-radius:99px;padding:6px 11px;font-size:12px;color:#f0fdfa;}
.ila-section {font-weight:800;color:#14213d;font-size:20px;margin:6px 0 2px;}
.ila-course {border:1px solid #e2e8f0;border-radius:17px;padding:17px 18px;background:linear-gradient(145deg,#fff,#f8fbff);min-height:180px;}
.ila-course h3 {font-size:18px;color:#14213d;margin:0 0 8px;}
.ila-course p {font-size:13px;color:#64748b;line-height:1.5;}
.ila-tag {display:inline-block;border-radius:99px;padding:4px 9px;font-size:11px;font-weight:800;background:#e6f6ef;color:#087f5b;margin-bottom:9px;}
.ila-paid {background:#fff7e6;color:#9a5b00;}
div[data-testid="stMetric"] {background:#f8fafc;border:1px solid #e2e8f0;padding:12px;border-radius:14px;}
</style>
""", unsafe_allow_html=True)

now = datetime.now(IST)
st.markdown(f"""
<section class="ila-hero">
  <div class="ila-brand">
    <div class="ila-mark">🎓</div>
    <div>
      <div class="ila-kicker">Learn • Practice • Grow</div>
      <div class="ila-title">Incredible Learning Academy</div>
      <div class="ila-sub">A complete learning space for competitive examinations, professional development,
      management, computer skills and technical education.</div>
    </div>
  </div>
  <div class="ila-meta">
    <span class="ila-pill">📅 {now.strftime('%A, %d %B %Y')}</span>
    <span class="ila-pill">📚 Courses, lessons & practice</span>
    <span class="ila-pill">🔐 Student learning portal</span>
  </div>
</section>
""", unsafe_allow_html=True)

st.write("")
NAV = [
    "Learning Library",
    "Daily Learning & Practice",
    "Free Courses",
    "Competitive Exam Preparation",
    "Professional & Management Courses",
    "Technical & Skill Development",
    "Education News & Updates",
]
nav_display = {
    "Learning Library":"Learning\nLibrary",
    "Daily Learning & Practice":"Daily Learning\n& Practice",
    "Free Courses":"Free\nCourses",
    "Competitive Exam Preparation":"Exam\nPreparation",
    "Professional & Management Courses":"Professional\nCourses",
    "Technical & Skill Development":"Technical &\nSkills",
    "Education News & Updates":"Education\nUpdates",
}
selected = st.radio("LEARNING AREAS", NAV, horizontal=True, label_visibility="collapsed",
                    format_func=lambda x: nav_display[x], key="ila_frontend_navigation")

# Existing Firebase login component and backend role verification are retained.
with st.container(border=True):
    a, b = st.columns([3, 1])
    with a:
        st.markdown("### 🔐 Student / Administrator Account")
        st.caption("Sign in using your existing email or mobile OTP login.")
    with b:
        if st.session_state.get("imt_firebase_auth"):
            st.success("Signed in")
    auth_data = render_firebase_login()

id_token = None
if isinstance(auth_data, dict):
    id_token = auth_data.get("idToken") or auth_data.get("id_token")
elif auth_data:
    id_token = getattr(auth_data, "idToken", None) or getattr(auth_data, "id_token", None)

status_data: dict[str, Any] = {}
if id_token:
    try:
        rr = requests.get(f"{API_BASE}/subscription-status",
                          headers={"Authorization":f"Bearer {id_token}"}, timeout=12)
        if rr.ok:
            status_data = rr.json()
            st.session_state["imt_is_admin"] = status_data.get("is_admin") is True
        elif rr.status_code == 401:
            st.warning("Your login session needs refreshing. Please sign in again.")
    except requests.RequestException:
        st.caption("Account status is temporarily unavailable. Course previews remain accessible.")

subs = status_data.get("subscriptions", {}) or {}
course_access = status_data.get("courses", {}) or {}
is_admin = status_data.get("is_admin") is True

# Course catalogue: lessons are authored educational content, not placeholders.
COURSES = {
 "quant": {"title":"Quantitative Aptitude Foundations","category":"Free course","level":"Beginner","lessons":[
  ("Number Systems & Simplification","A number system classifies numbers as natural, whole, integers, rational and irrational. Follow BODMAS for expressions: brackets, orders, division, multiplication, addition and subtraction. Example: 18 + 6 ÷ 3 × 2 = 22 because division and multiplication are evaluated left to right before addition.","Practice: (36 ÷ 6) × 4 + 5 = ? Answer: 29."),
  ("Percentages","Percent means per hundred. To find x% of N, calculate xN/100. Percentage change = (change/original) × 100. Example: 20% of 450 = 90. If a price rises from 200 to 230, the increase is 15%.","Practice: Find 15% of 640. Answer: 96."),
  ("Ratio & Proportion","A ratio compares quantities in the same units. Simplify by dividing both terms by their greatest common divisor. If A:B = 2:3 and the total is 50, total parts are 5; one part is 10, so A=20 and B=30.","Practice: Divide 720 in the ratio 5:7. Answer: 300 and 420."),
  ("Average","Average = sum of observations ÷ number of observations. Total = average × count. If the average of five numbers is 18, their total is 90. When one value changes, adjust the total before recalculating.","Practice: Average of 12, 16, 20 and 24? Answer: 18."),
  ("Time, Speed & Distance","Speed = distance/time; distance = speed × time; time = distance/speed. Convert km/h to m/s by multiplying by 5/18. A vehicle travelling 60 km/h for 2.5 hours covers 150 km.","Practice: Distance covered at 45 km/h in 2 hours. Answer: 90 km.") ]},
 "hr": {"title":"Human Resource Management Essentials","category":"Free course","level":"Beginner","lessons":[
  ("Introduction to HRM","Human Resource Management is the planned process of acquiring, developing, motivating and retaining employees. Its core purpose is to align workforce capability with organisational goals while supporting fairness, safety and employee development.","Check: Name four core HRM activities. Answer: Recruitment, development, performance management and retention."),
  ("Recruitment & Selection","Recruitment attracts a pool of suitable applicants; selection evaluates candidates and chooses the best match. A structured process includes job analysis, job description, sourcing, screening, interviews, reference checks and a documented offer.","Check: How does recruitment differ from selection? Answer: Recruitment attracts applicants; selection assesses and chooses."),
  ("Training & Development","Training improves performance in a current role; development prepares people for broader or future responsibilities. A training cycle identifies needs, sets measurable objectives, selects methods, delivers learning and evaluates results.","Check: What are the four stages of a training cycle? Answer: Identify, design, deliver and evaluate."),
  ("Performance Management","Performance management is a continuous cycle of setting expectations, coaching, reviewing results and improving capability. Useful objectives are specific, measurable, achievable, relevant and time-bound (SMART). Feedback should be timely and evidence-based.","Check: Expand SMART. Answer: Specific, Measurable, Achievable, Relevant and Time-bound."),
  ("Employee Engagement & Workplace Ethics","Engagement reflects employees' commitment and willingness to contribute. It is supported by clear communication, respect, recognition, growth opportunities and safe working conditions. Ethical HR practice protects confidentiality and applies policies consistently.","Check: Give two ways to strengthen engagement. Answer: Recognition and meaningful development opportunities.") ]},
 "computer": {"title":"Computer & Digital Productivity","category":"Free course","level":"Beginner","lessons":[
  ("Computer Fundamentals","A computer accepts input, processes data, stores information and produces output. Hardware includes physical components; software contains instructions. The operating system manages memory, files, devices and applications.","Check: Give one example each of hardware and software. Answer: Keyboard and operating system."),
  ("Files, Folders & Cloud Storage","Use clear filenames, meaningful folders and regular backups. Cloud storage synchronises files across authorised devices, but sharing permissions must be checked. Keep a separate backup of important work and avoid public links for confidential files.","Check: Why use versioned filenames? Answer: To identify revisions and reduce accidental overwriting."),
  ("Spreadsheet Basics","A spreadsheet stores data in cells arranged in rows and columns. Formulas begin with =. SUM adds values, AVERAGE calculates a mean, COUNT counts numeric cells and IF applies a condition. Use clear headings and consistent data formats.","Check: Which formula adds cells B2 through B8? Answer: =SUM(B2:B8)."),
  ("Internet & Email Skills","Use descriptive email subjects, concise messages and verify recipients before sending attachments. HTTPS encrypts data in transit between browser and website. Treat unexpected links and attachments cautiously, even when a message appears familiar.","Check: What does HTTPS indicate? Answer: An encrypted connection to the website."),
  ("Cybersecurity & Digital Safety","Use unique passwords, a password manager and multi-factor authentication. Never share OTPs or recovery codes. Update devices and applications, lock unattended screens and report suspicious activity promptly.","Check: Should an OTP be shared with support staff? Answer: No, never share an OTP.") ]},
 "exam": {"title":"Competitive Examination Preparation","category":"Premium course","level":"Foundation to intermediate","lessons":[
  ("Understand the Syllabus & Exam Pattern","Start with the official notification and syllabus. Record subjects, question formats, marks, negative marking and time limits. Build a topic tracker and prioritise topics by syllabus weight, current proficiency and available study time.","Task: Create a topic tracker with columns for topic, confidence, practice score and revision date."),
  ("Reasoning Ability","Reasoning questions test relationships and logical rules. For series, identify the changing difference or pattern. For syllogisms, use set diagrams and follow only conclusions guaranteed by the statements. Avoid assumptions based on real-world knowledge.","Practice: 2, 6, 12, 20, 30, __. Answer: 42; successive differences are 4, 6, 8, 10, 12."),
  ("General Awareness & Current Affairs","Study static general knowledge alongside current events. Maintain brief notes with the date, institution, policy or event, and why it matters. Verify facts from official sources and revise notes weekly rather than collecting unstructured headlines.","Task: Prepare a weekly one-page current-affairs summary and verify each item from an official source."),
  ("Study Planning & Revision","Use a realistic weekly timetable with focused sessions, breaks and spaced revision. After learning a topic, retrieve it from memory without looking at notes. Revisit difficult topics after increasing intervals and keep an error log.","Task: Plan three revision sessions for a topic over the next seven days."),
  ("Mock Tests & Error Analysis","Attempt mocks under exam-like time limits. Classify errors as concept gaps, misreading, calculation mistakes or time pressure. Review every incorrect and guessed answer, then practise the underlying skill before the next mock.","Task: After a mock, record accuracy, time spent and the three most frequent error types.") ]},
 "management": {"title":"Business & Management Skills","category":"Premium course","level":"Intermediate","lessons":[
  ("Principles of Management","Management coordinates people and resources through planning, organising, leading and controlling. Planning defines objectives; organising allocates responsibilities; leading motivates teams; controlling compares results with standards and corrects gaps.","Check: List the four core management functions. Answer: Planning, organising, leading and controlling."),
  ("Organisational Behaviour & Leadership","Organisational behaviour studies how individuals and groups act at work. Effective leaders clarify purpose, listen, delegate appropriately and provide feedback. Leadership style should fit team capability, task complexity and organisational context.","Task: Describe one situation where coaching leadership is more suitable than directive leadership."),
  ("Management Information Systems","An MIS converts reliable data into useful information for planning and control. Good reports are accurate, relevant, timely and understandable. Define each metric clearly and identify its source, owner, update frequency and limitations.","Check: Why must a KPI have a clear definition? Answer: To ensure consistent interpretation and comparison."),
  ("Quality Management & Continuous Improvement","Quality management focuses on meeting customer and process requirements. The PDCA cycle means Plan, Do, Check and Act. Teams identify a problem, test a change, measure results and standardise improvements that work.","Task: Apply PDCA to reduce delays in a routine office process."),
  ("Project Planning & Team Coordination","A project has a defined objective, scope, schedule and resources. Break work into deliverables, assign owners, identify dependencies and track risks. Regular status reviews should focus on progress, blockers, decisions and next actions.","Check: What is a project dependency? Answer: A task or deliverable that relies on another task being completed.") ]},
 "technical": {"title":"Technical & Skill Development","category":"Premium course","level":"Foundation to intermediate","lessons":[
  ("Competency-Based Learning","A competency combines knowledge, practical skills and appropriate workplace behaviour. Define observable performance criteria, demonstrate the task, allow guided practice and assess the learner against a transparent standard.","Task: Write three observable criteria for safe use of a common workshop tool."),
  ("Workplace Health & Safety","Safety begins with hazard identification and risk assessment. Follow approved procedures, use appropriate protective equipment, maintain clear work areas and report unsafe conditions. Stop work when an immediate danger is identified and follow site emergency procedures.","Check: What is the first step in risk control? Answer: Identify the hazard and assess the risk."),
  ("Problem Solving & Troubleshooting","A systematic approach is: define the problem, gather evidence, identify possible causes, test the most likely cause, implement a safe fix and verify the result. Record the solution so the issue can be prevented or resolved consistently.","Task: Create a five-step troubleshooting checklist for a device or process you know."),
  ("Digital Tools for the Workplace","Digital productivity tools support documentation, communication, scheduling and data handling. Choose tools based on the task, protect access credentials and maintain consistent file structures. Check data before sharing or using it for decisions.","Task: Design a simple digital checklist for a recurring work activity."),
  ("Practical Assessment & Portfolio","A skills portfolio records tasks completed, evidence produced, feedback received and competencies demonstrated. Evidence may include work samples, checklists, project records and assessor feedback, subject to privacy and workplace rules.","Task: Create a portfolio entry with task, method, evidence, outcome and learning reflection.") ]},
}

FREE_IDS = ["quant", "hr", "computer"]
PAID_COURSES = [
    {"id":"exam", "title":"Competitive Examination Preparation", "desc":"Structured reasoning, general awareness, planning, mock-test strategy and revision.", "entitlement":"competitive_exam", "plan_id":"course_competitive", "plan_label":"Lifetime course access — ₹3,000"},
    {"id":"management", "title":"Professional & Management Skills", "desc":"Management principles, leadership, MIS, quality and project coordination.", "entitlement":"professional_management", "plan_id":"course_management", "plan_label":"Lifetime course access — ₹3,000"},
    {"id":"technical", "title":"Technical & Skill Development", "desc":"Competency-based learning, workplace safety, troubleshooting and practical assessment.", "entitlement":"technical_skill", "plan_id":"course_technical", "plan_label":"Lifetime course access — ₹3,000"},
]


def render_lesson(course_id: str):
    course = COURSES[course_id]
    st.markdown(f"## {course['title']}")
    st.caption(f"{course['category']} • {course['level']} • {len(course['lessons'])} lessons")
    lesson_names = [item[0] for item in course["lessons"]]
    choice = st.selectbox("Choose a lesson", lesson_names, key=f"lesson_{course_id}")
    lesson = next(item for item in course["lessons"] if item[0] == choice)
    st.markdown(f"### {lesson[0]}")
    st.write(lesson[1])
    with st.expander("Practice / self-assessment", expanded=True):
        st.write(lesson[2])


def render_paid_card(course: dict):
    active = is_admin or bool((course_access.get(course["entitlement"]) or {}).get("active"))
    with st.container(border=True):
        st.markdown(f"### {course['title']}")
        st.write(course["desc"])
        if active:
            st.success("Course access active" if not is_admin else "Administrator access")
            render_lesson(course["id"])
            expiry = (course_access.get(course["entitlement"]) or {}).get("expires_at")
            if expiry:
                st.caption(f"Access valid until: {expiry}")
            return
        st.info("Preview the course outline. Pay ₹3,000 once to unlock lifetime access to this course.")
        st.markdown("**Lifetime access:** 5 structured lessons, examples, practice tasks and self-assessment. **Price: ₹3,000 (one-time payment).**")
        if not id_token:
            st.warning("Sign in above before subscribing.")
            return
        if st.button("Subscribe Now", type="primary", key=f"ila_subscribe_{course['id']}", use_container_width=True):
            try:
                with st.spinner("Creating your secure Razorpay checkout session…"):
                    response = requests.post(
                        f"{API_BASE}/create-order",
                        json={"plan_id":course["plan_id"]},
                        headers={"Authorization":f"Bearer {id_token}"},
                        timeout=25,
                    )
                if not response.ok:
                    try:
                        detail = response.json().get("detail", response.text)
                    except ValueError:
                        detail = response.text
                    raise RuntimeError(str(detail))
                order = response.json()
                checkout_config = order.get("checkout")
                if not checkout_config:
                    raise RuntimeError("Payment service did not return the on-site Razorpay checkout configuration. Deploy the updated payment_api.py first.")
                st.session_state[f"ila_checkout_{course['id']}"] = checkout_config
            except Exception as exc:
                st.error(f"Could not start checkout: {exc}")
        checkout = st.session_state.get(f"ila_checkout_{course['id']}")
        if checkout:
            # Restore the dedicated order-summary interface shown before Razorpay Checkout.
            # Razorpay's standard payment-options modal is still opened by the green button.
            checkout_json = json.dumps(checkout, ensure_ascii=False).replace("</", "<\\/")
            checkout_html = r'''<!doctype html>
<html><head><meta name="viewport" content="width=device-width, initial-scale=1">
<style>
*{box-sizing:border-box}body{margin:0;background:#f3f6fc;color:#172334;font-family:Arial,Helvetica,sans-serif}
.wrap{max-width:760px;margin:0 auto;padding:18px 10px 24px}
.panel{background:#fff;border:1px solid #e5eaf0;border-radius:24px;padding:24px 22px;margin-bottom:16px;box-shadow:0 8px 26px rgba(15,23,42,.045)}
.brand{display:flex;align-items:center;gap:12px;margin:4px 0 18px}.logo{width:48px;height:48px;border-radius:14px;background:#079b79;color:white;display:grid;place-items:center;font-weight:800;font-size:20px}
.brand-title{font-size:19px;font-weight:750}.brand-sub{color:#748094;font-size:13px;margin-top:3px}
.eyebrow{font-size:12px;letter-spacing:1.3px;text-transform:uppercase;font-weight:800;color:#07866a}
h1{font-size:clamp(25px,5vw,34px);line-height:1.15;letter-spacing:-.7px;margin:14px 0}
.lead{font-size:16px;line-height:1.65;color:#687487;margin:0}
.features{display:grid;gap:14px;margin-top:22px}.feature{display:flex;gap:12px;align-items:flex-start;color:#596576;font-size:15px;line-height:1.4}.tick{width:27px;height:27px;flex:none;border-radius:50%;background:#e8f8f1;color:#087b5b;display:grid;place-items:center;font-weight:900}
h2{font-size:19px;margin:0 0 20px}.plan{background:#f8fafc;border:1px solid #e5eaf0;border-radius:17px;padding:18px}.muted{font-size:14px;color:#748094}.planname{font-size:20px;font-weight:750;line-height:1.3;margin-top:7px}.price{font-size:38px;font-weight:850;letter-spacing:-1px;color:#078260;margin-top:12px}.price small{font-size:15px;color:#758094;font-weight:600;letter-spacing:0}
.rule{height:1px;background:#edf0f4;margin:22px 0}.total{display:flex;justify-content:space-between;align-items:center;font-size:18px;font-weight:750}.secure{font-size:13px;color:#7a8493;line-height:1.55;margin:20px 0}
button{width:100%;border:0;border-radius:13px;padding:17px 16px;font-size:17px;font-weight:800;cursor:pointer}.pay{background:linear-gradient(135deg,#078260,#079d78);color:#fff;box-shadow:0 8px 18px rgba(7,130,96,.16)}.pay:disabled{opacity:.65;cursor:wait}.check{margin-top:10px;background:#eff6f4;color:#087b5b;border:1px solid #dcebe5;font-size:15px;padding:14px}.status{display:none;margin-top:13px;border-radius:12px;padding:13px;font-size:13px;line-height:1.5}.status.show{display:block}.status.info{background:#eff6ff;color:#1d4ed8}.status.error{background:#fff1f2;color:#be123c}.status.success{background:#ecfdf5;color:#047857}.back{display:block;margin-top:20px;color:#4b5869;text-decoration:none;font-weight:650;font-size:14px}.foot{text-align:center;color:#98a1ae;font-size:12px;padding:6px}
</style></head><body><main class="wrap">
<header class="brand"><div class="logo">IL</div><div><div class="brand-title">Incredible Learning Academy</div><div class="brand-sub">Secure subscription checkout</div></div></header>
<section class="panel"><div class="eyebrow">Secure payment</div><h1>Complete your subscription</h1><p class="lead">You are one step away from accessing your course. Payments are securely processed by Razorpay. Your access is enabled only after payment verification.</p>
<div class="features"><div class="feature"><span class="tick">✓</span><span>Secure payment processing by Razorpay</span></div><div class="feature"><span class="tick">✓</span><span>UPI, Net Banking, cards and other methods available when enabled on your Razorpay account</span></div><div class="feature"><span class="tick">✓</span><span>Lifetime course access is activated after server-side payment verification</span></div></div></section>
<section class="panel"><h2>Order summary</h2><div class="plan"><div class="muted">Selected course</div><div class="planname" id="plan-name"></div><div class="price" id="price"></div></div>
<div class="rule"></div><div class="total"><span>Total payable</span><span id="total"></span></div><p class="secure">🔒 Your payment details are handled by Razorpay. Do not close this page while payment confirmation is in progress.</p>
<button class="pay" id="pay-button" type="button">Pay securely with Razorpay</button><button class="check" id="check-button" type="button">Check payment status</button><div id="status" class="status info" aria-live="polite"></div><a class="back" href="javascript:history.back()">← Return to Incredible Learning Academy</a></section>
<div class="foot">Incredible Learning Academy · Secure checkout</div></main>
<script src="https://checkout.razorpay.com/v1/checkout.js"></script><script>
const cfg=__CHECKOUT_CONFIG__;
const payButton=document.getElementById('pay-button'),checkButton=document.getElementById('check-button'),statusBox=document.getElementById('status');
document.getElementById('plan-name').textContent=cfg.description||'Lifetime Course Access';
document.getElementById('price').innerHTML='₹'+(Number(cfg.amount)/100).toLocaleString('en-IN',{minimumFractionDigits:2,maximumFractionDigits:2})+' <small>INR</small>';
document.getElementById('total').textContent='₹'+(Number(cfg.amount)/100).toLocaleString('en-IN',{minimumFractionDigits:2,maximumFractionDigits:2});
let paymentResponseReceived=false;
function showStatus(message,kind){statusBox.textContent=message;statusBox.className='status show '+kind;}
function paymentConfirmed(){showStatus('Payment verified and lifetime course access activated. Return to the course page and refresh course access.','success');payButton.disabled=true;payButton.textContent='Payment successful';checkButton.disabled=true;}
async function checkPaymentStatus(){checkButton.disabled=true;checkButton.textContent='Checking…';try{const r=await fetch(cfg.status_url,{cache:'no-store'});const d=await r.json().catch(()=>({}));if(!r.ok)throw new Error(d.detail||'Status check failed');if(d.status==='paid'){paymentConfirmed();return;}showStatus('Payment is not confirmed yet. If you have just paid, wait and check again. Do not pay twice while status is pending.','info');}catch(e){showStatus('Could not check payment status: '+e.message,'error');}finally{if(!statusBox.classList.contains('success')){checkButton.disabled=false;checkButton.textContent='Check payment status';}}}
async function verifyPayment(result){paymentResponseReceived=true;payButton.disabled=true;payButton.textContent='Verifying payment…';showStatus('Payment received. Verifying securely and activating lifetime course access…','info');try{const r=await fetch(cfg.verify_url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({razorpay_order_id:result.razorpay_order_id,razorpay_payment_id:result.razorpay_payment_id,razorpay_signature:result.razorpay_signature})});const d=await r.json().catch(()=>({}));if(!r.ok)throw new Error(d.detail||'Verification is pending');paymentConfirmed();}catch(e){showStatus('Payment may have succeeded, but verification is pending. Do not pay again. Use Check payment status. '+e.message,'error');checkButton.disabled=false;}}
payButton.addEventListener('click',function(){if(typeof Razorpay==='undefined'){showStatus('Razorpay Checkout could not load. Check your connection and reload.','error');return;}payButton.disabled=true;payButton.textContent='Opening Razorpay…';const checkout=new Razorpay({key:cfg.key,amount:cfg.amount,currency:cfg.currency,name:cfg.name,description:cfg.description,order_id:cfg.order_id,handler:verifyPayment,theme:{color:'#078260'},retry:{enabled:true},modal:{ondismiss:function(){if(!paymentResponseReceived){payButton.disabled=false;payButton.textContent='Pay securely with Razorpay';}showStatus('Checkout closed. If you completed payment, check its status before trying again.','info');}}});checkout.on('payment.failed',function(resp){const err=resp&&resp.error?resp.error:{};paymentResponseReceived=false;payButton.disabled=false;payButton.textContent='Try payment again';showStatus('Payment was not completed: '+(err.description||err.reason||'Please choose another enabled method.'),'error');});checkout.open();});
checkButton.addEventListener('click',checkPaymentStatus);
</script></body></html>'''
            checkout_html = checkout_html.replace("__CHECKOUT_CONFIG__", checkout_json)
            components.html(checkout_html, height=760, scrolling=True)



if selected == "Learning Library":
    st.markdown("<div class='ila-section'>Learning Library</div>", unsafe_allow_html=True)
    st.write("Browse free learning materials and premium structured courses across examination preparation, management and technical skills.")
    c1,c2,c3 = st.columns(3)
    c1.metric("Free courses", "3")
    c2.metric("Premium courses", "3")
    c3.metric("Prepared lessons", "30")
    st.markdown("### Free learning")
    cols=st.columns(3)
    for col,cid in zip(cols,FREE_IDS):
        with col:
            st.markdown(f"<div class='ila-course'><span class='ila-tag'>FREE COURSE</span><h3>{COURSES[cid]['title']}</h3><p>5 lessons with notes, examples and self-assessment.</p></div>",unsafe_allow_html=True)
    st.markdown("### Premium learning")
    cols=st.columns(3)
    for col,course in zip(cols,PAID_COURSES):
        with col:
            # Render the complete premium card here, including the existing
            # Subscribe Now action and hosted Razorpay checkout link.
            render_paid_card(course)

elif selected == "Daily Learning & Practice":
    st.markdown("## Daily Learning & Practice")
    st.write("Use these short learning routines to build consistency.")
    st.markdown("1. Review one concept from a lesson.\n2. Write a short summary from memory.\n3. Solve the practice task without looking at the answer.\n4. Record errors and revisit the topic later.")
    st.info("Daily practice checklist")
    for item in ["Read one lesson","Write five key points","Attempt the practice question","Review mistakes","Plan the next study session"]:
        st.checkbox(item, key="daily_"+item)

elif selected == "Free Courses":
    st.markdown("## Free Courses")
    cols=st.columns(3)
    for col,cid in zip(cols,FREE_IDS):
        with col:
            st.markdown(f"<div class='ila-course'><span class='ila-tag'>FREE</span><h3>{COURSES[cid]['title']}</h3><p>5 lessons • Notes • Practice</p></div>",unsafe_allow_html=True)
    chosen=st.selectbox("Open a free course",FREE_IDS,format_func=lambda x:COURSES[x]["title"],key="free_course_pick")
    render_lesson(chosen)

elif selected == "Competitive Exam Preparation":
    st.markdown("## Competitive Exam Preparation")
    render_paid_card(PAID_COURSES[0])

elif selected == "Professional & Management Courses":
    st.markdown("## Professional & Management Courses")
    render_paid_card(PAID_COURSES[1])

elif selected == "Technical & Skill Development":
    st.markdown("## Technical & Skill Development")
    render_paid_card(PAID_COURSES[2])

elif selected == "Education News & Updates":
    st.markdown("## Education News & Updates")
    st.write("Learning announcements, study guidance and course updates from Incredible Learning Academy.")
    st.info("Course announcements will appear here when published by the academy administrator.")

if id_token and not is_admin:
    st.divider()
    if st.button("Refresh course subscription access", key="ila_refresh_access"):
        st.rerun()

st.divider()
st.caption("Incredible Learning Academy • Learn with structured lessons, practise regularly and build practical skills.")
st.caption("Course content is educational material. Exam syllabuses and official requirements should always be checked against the relevant examining authority.")
