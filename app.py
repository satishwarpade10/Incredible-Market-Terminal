from datetime import datetime
from pathlib import Path
import requests
import streamlit as st
from firebase_login import render_firebase_login, logout_firebase_user

APP_NAME = "Incredible Learning Academy"
PAYMENT_API_BASE_URL = "https://imt-payment-api.onrender.com"

st.set_page_config(page_title=APP_NAME, page_icon="📚", layout="wide", initial_sidebar_state="expanded")

st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;600;700;800&family=Manrope:wght@500;600;700;800&display=swap');
:root{--ink:#14243a;--muted:#66758a;--line:#e5ebf2;--green:#087a55;--green2:#0ca678;--pale:#effaf5}
html,body,[class*="css"]{font-family:'DM Sans',sans-serif;color:var(--ink)}
.block-container{max-width:1440px;padding-top:1.1rem;padding-bottom:2.5rem}
.ila-hero{border:1px solid #dfe9e5;border-radius:22px;padding:24px 28px;background:linear-gradient(115deg,#f2fbf6 0%,#ffffff 58%,#eef6ff 100%);box-shadow:0 8px 26px rgba(19,45,67,.06);margin-bottom:18px}
.ila-brand{display:flex;align-items:center;gap:18px}.ila-mark{width:66px;height:66px;display:grid;place-items:center;border-radius:18px;background:linear-gradient(135deg,#087a55,#0ca678);color:white;font-size:31px;box-shadow:0 8px 20px #087a5530;flex:none}.ila-title{font-family:Manrope,sans-serif;font-size:clamp(25px,3.1vw,39px);font-weight:800;letter-spacing:-1.1px;line-height:1.12;color:#102b3b}.ila-sub{font-size:14px;color:#64758a;margin-top:8px;max-width:780px;line-height:1.55}.ila-pills{display:flex;flex-wrap:wrap;gap:8px;margin-top:15px}.ila-pill{font-size:11px;font-weight:700;color:#176548;background:#e5f6ed;border:1px solid #ccebd9;border-radius:999px;padding:6px 10px}
.ila-section{font-family:Manrope,sans-serif;font-size:19px;font-weight:800;color:#173047;margin:4px 0 12px}
.ila-card{border:1px solid var(--line);border-radius:17px;padding:18px 18px 16px;background:#fff;box-shadow:0 4px 16px rgba(20,40,60,.045);height:100%}
.ila-card h3{font-family:Manrope,sans-serif;font-size:17px;line-height:1.3;margin:7px 0 8px;color:#142b40}.ila-card p{font-size:13px;color:var(--muted);line-height:1.55;min-height:60px}.ila-tag{display:inline-block;border-radius:999px;background:#edf8f2;color:#087a55;font-size:10px;font-weight:800;padding:5px 9px;letter-spacing:.3px}.ila-premium{background:#f1f5ff;color:#3155a5}.ila-card ul{padding-left:18px;color:#5b6b7e;font-size:12px;line-height:1.8}
.stButton button[kind="primary"]{background:linear-gradient(135deg,#087a55,#0ca678);border:0;border-radius:10px;min-height:43px;font-weight:800;color:white}.stButton button{border-radius:10px;font-weight:700}
div[data-testid="stVerticalBlockBorderWrapper"]{border-radius:16px;border-color:#e2e9ef}
@media(max-width:640px){.ila-hero{padding:17px}.ila-mark{width:54px;height:54px;font-size:25px}.ila-sub{font-size:12px}.block-container{padding-left:1rem;padding-right:1rem}}
</style>
""",unsafe_allow_html=True)

# Education-first header with a neutral book icon; no legacy brand image is displayed.
now = datetime.now().strftime("%d %b %Y")
st.markdown(f"""
<div class="ila-hero"><div class="ila-brand"><div class="ila-mark" aria-hidden="true">📚</div><div><div class="ila-title">{APP_NAME}</div>
<div class="ila-sub">Learn. Practice. Grow. A complete learning platform for competitive examinations, management, computer skills and technical education.</div>
<div class="ila-pills"><span class="ila-pill">FREE LEARNING</span><span class="ila-pill">PREMIUM COURSES</span><span class="ila-pill">STUDENT DEVELOPMENT</span><span class="ila-pill">{now}</span></div></div></div></div>
""",unsafe_allow_html=True)

# Existing Firebase authentication is retained.
with st.container(border=True):
    auth_state = st.session_state.get("imt_firebase_auth")
    is_admin = st.session_state.get("imt_is_admin") is True
    account_label = "Administrator Account" if is_admin else ("Student Account" if auth_state else "Student / Administrator Login")
    st.markdown(f"### 🔐 {account_label}")
    st.caption("Sign in with your existing email or mobile login to access your learning dashboard and subscriptions.")
    auth_data = render_firebase_login()
    if isinstance(auth_data, dict):
        token = auth_data.get("idToken") or auth_data.get("id_token")
        if token:
            try:
                plan_catalog_resp = requests.get(f"{PAYMENT_API_BASE_URL}/plans", timeout=10)
                if plan_catalog_resp.ok:
                    st.session_state["ila_plan_catalog"] = plan_catalog_resp.json()
            except requests.RequestException:
                pass
            try:
                resp = requests.get(f"{PAYMENT_API_BASE_URL}/subscription-status",headers={"Authorization":f"Bearer {token}"},timeout=10)
                if resp.ok:
                    status_data = resp.json()
                    st.session_state["ila_is_admin"] = status_data.get("is_admin") is True
                    st.session_state["imt_is_admin"] = status_data.get("is_admin") is True
                    if status_data.get("is_admin"):
                        st.success("Administrator access verified")
                        with st.expander("Education Administration"):
                            st.write("Use this account to review course subscriptions and manage the learning platform.")
            except requests.RequestException:
                st.caption("Account status is temporarily unavailable. Login remains available.")

# Main navigation mirrors the former website's multi-module layout, with education-only destinations.
modules = ["Learning Library","Daily Learning & Practice","Free & Premium Courses","Skill Development","Exam Preparation","Education News & Updates"]
selected = st.radio("LEARNING MODULES",modules,horizontal=True,label_visibility="collapsed",key="ila_learning_navigation")
st.divider()

COURSES_FREE = [
    ("Quantitative Aptitude — Foundation","Build confidence in arithmetic, percentages, ratios, averages and everyday problem solving.",["Number system and simplification","Percentages, ratio and proportion","Averages and mixtures","Time, speed and distance","Practice exercises"]),
    ("HR Management — Essentials","Understand the foundations of human-resource management and workplace practices.",["Introduction to HRM","Recruitment and selection","Training and development","Performance appraisal","Employee engagement"]),
    ("Computer Skills — Digital Basics","Develop practical computer and digital-literacy skills for study and work.",["Computer fundamentals","Operating systems and files","Internet and email","Word processing and spreadsheets","Digital safety"]),
]
COURSES_PAID = [
    ("Competitive Examination Preparation","A structured programme covering aptitude, reasoning, general awareness and exam practice.","course_competitive",["Quantitative aptitude","Logical reasoning","General awareness","Exam strategy and mock tests"]),
    ("Business & HR Management","A professional learning track covering management, HR, MIS and quality practices.","course_management",["Principles of management","Human resource management","MIS and quantitative techniques","Quality, operations and leadership"]),
    ("Technical & Skill Development","Build technical foundations, employability skills and practical digital capability.","course_technical",["Technical fundamentals","Workplace and employability skills","Digital productivity","Skill development frameworks"]),
]

# Original course notes below are authored learning materials, not just course titles.
# Each lesson includes an explanation, key points and a short self-check activity.
COURSE_MATERIALS = {
"Quantitative Aptitude — Foundation": [
 {"title":"Number system and simplification","notes":"A number system is a way to represent quantities. Natural numbers are 1, 2, 3…; whole numbers include 0; integers include negative numbers. Fractions represent parts of a whole, while decimals express fractions using place value. Follow BODMAS/PEMDAS when simplifying expressions: brackets, orders, division and multiplication, addition and subtraction. For operations of equal priority, work from left to right.","example":"Simplify 18 + 24 ÷ 6 × 2. First divide: 24 ÷ 6 = 4; multiply: 4 × 2 = 8; add: 18 + 8 = 26.","check":"Simplify 36 − 8 × 3 + 4.","answer":"16 (multiply first: 36 − 24 + 4)."},
 {"title":"Percentages, ratio and proportion","notes":"Percent means per hundred. To convert a percentage to a fraction, divide by 100; to find x% of a number, multiply the number by x/100. A ratio compares quantities in the same units. Simplify a ratio by dividing both terms by their greatest common divisor. Two ratios are proportional when their cross-products are equal.","example":"15% of 800 = 800 × 15/100 = 120. The ratio 24:36 simplifies to 2:3.","check":"A value of ₹500 increases by 12%. What is the new value?","answer":"₹560; increase = ₹60."},
 {"title":"Averages and mixtures","notes":"The arithmetic average is total of observations divided by the number of observations. If the average of five values is 18, their total is 5 × 18 = 90. For a mixture, calculate the total quantity or total value first, then divide by the combined quantity. Do not average two averages unless their group sizes are equal.","example":"Average of 12, 16, 20 and 24 = 72/4 = 18.","check":"The average of 6 numbers is 14. What is their total?","answer":"84."},
 {"title":"Time, speed and distance","notes":"Speed = distance ÷ time; distance = speed × time; time = distance ÷ speed. Keep units consistent. Convert km/h to m/s by multiplying by 5/18; convert m/s to km/h by multiplying by 18/5. For equal distances at two speeds, average speed is the harmonic mean: 2ab/(a+b).", "example":"A vehicle travels 150 km in 3 hours. Average speed = 150/3 = 50 km/h.","check":"How far does a train travel at 60 km/h in 2.5 hours?","answer":"150 km."},
 {"title":"Practice and exam method","notes":"Read the question carefully, identify the required quantity, write the relevant formula, substitute values with units, and estimate whether the answer is reasonable. In timed tests, solve direct questions first, mark lengthy questions for review, and maintain an error log. Practise accuracy before increasing speed.","example":"For a profit question, profit = selling price − cost price; profit % = profit ÷ cost price × 100.","check":"Cost price is ₹400 and selling price is ₹460. Find profit percentage.","answer":"15%; profit ₹60, so 60/400 × 100."}
],
"HR Management — Essentials": [
 {"title":"Introduction to HRM","notes":"Human Resource Management (HRM) is the organised process of acquiring, developing, motivating and retaining people so that organisational and employee goals can be achieved. Core functions include human-resource planning, job analysis, recruitment, selection, training, performance management, compensation, employee relations, health and safety, and compliance. HR decisions should be fair, consistent, documented and aligned with organisational objectives.","example":"If a department expects 10 additional employees next quarter, HR planning estimates the roles, skills, budget and recruitment timeline before vacancies arise.","check":"Name any four core HRM functions.","answer":"Examples: planning, recruitment, selection, training, performance management and compensation."},
 {"title":"Recruitment and selection","notes":"Recruitment attracts a pool of eligible applicants; selection assesses applicants and chooses the most suitable candidate. A sound process starts with job analysis and a clear job description/person specification, followed by sourcing, application screening, structured interviews or work samples, reference checks where lawful, and a documented decision. Use job-related criteria and avoid discrimination.","example":"For a trainer role, criteria might include subject knowledge, communication, relevant qualification and a short teaching demonstration.","check":"How does selection differ from recruitment?","answer":"Recruitment attracts applicants; selection evaluates them and chooses a candidate."},
 {"title":"Training and development","notes":"Training improves skills for current work; development prepares employees for broader or future responsibilities. A training cycle includes needs analysis, measurable learning objectives, programme design, delivery and evaluation. Evaluation can consider learner reaction, knowledge gained, workplace behaviour and organisational results. Methods include demonstrations, mentoring, simulations, e-learning and on-the-job practice.","example":"If staff repeatedly make spreadsheet errors, a needs analysis may identify formula and data-validation gaps; a practical workshop can address them.","check":"What is the first step in a systematic training cycle?","answer":"Training needs analysis."},
 {"title":"Performance appraisal and feedback","notes":"Performance management is continuous goal-setting, coaching, review and improvement. Objectives should be clear and measurable. Appraisal evidence may include agreed targets, work quality, service standards and demonstrated competencies. Feedback should be specific, timely, respectful and focused on observable behaviour. A review should conclude with agreed development actions and follow-up dates.","example":"Instead of saying 'work faster', a manager can agree a measurable service target and provide coaching on the process causing delays.","check":"Why should performance feedback refer to observable evidence?","answer":"It makes feedback fair, specific, actionable and less dependent on personal opinion."},
 {"title":"Employee engagement and workplace relations","notes":"Employee engagement describes the degree to which employees feel committed to their work and organisation. It is supported by meaningful work, trust, communication, recognition, growth opportunities, safe conditions and fair treatment. Good employee relations use clear policies, listening mechanisms, grievance procedures and timely resolution. Confidentiality and consistent documentation are important.","example":"A regular team meeting with an action log can help surface workload problems and track whether agreed changes are implemented.","check":"Mention two practices that can support employee engagement.","answer":"Examples: recognition, fair treatment, communication, development opportunities and safe working conditions."}
],
"Computer Skills — Digital Basics": [
 {"title":"Computer fundamentals","notes":"A computer system includes hardware, software, data and users. The CPU processes instructions; RAM temporarily stores active data; storage devices retain files; input devices capture information; output devices present results. An operating system manages hardware, files, memory and applications. Use strong passwords, updates and backups to protect information.","example":"A keyboard is an input device, a monitor is an output device, RAM is temporary working memory and an SSD is persistent storage.","check":"Which component temporarily stores data used by active programmes?","answer":"RAM."},
 {"title":"Operating systems and file management","notes":"An operating system provides the environment in which applications run. Files should be organised in clearly named folders. Use meaningful filenames, consistent dates or version numbers, and appropriate formats. Understand the difference between copying, moving, renaming and deleting. Keep a second backup of important work in a separate location.","example":"A course folder might contain Notes, Assignments, Presentations and Assessments subfolders, with filenames such as HRM_Module_01_Notes.pdf.","check":"Why is a clear folder structure useful?","answer":"It makes files easier to find, maintain, share and back up."},
 {"title":"Internet, email and online safety","notes":"A web browser requests and displays web resources. HTTPS encrypts the connection between browser and website, but it does not prove that every website is trustworthy. Check sender addresses, domains and unexpected attachments. Phishing messages often create urgency or ask for passwords/OTP codes. Never share an OTP, password or recovery code with another person.","example":"If an email claims your account will close unless you open an attachment, independently visit the official service website instead of using the email link.","check":"Should you share a login OTP with someone claiming to be support?","answer":"No. OTPs and recovery codes must remain private."},
 {"title":"Word processing and spreadsheets","notes":"Word processors are used to create structured documents with headings, paragraphs, tables and page layout. Spreadsheets organise data in rows and columns. A formula begins with '='. Common functions include SUM, AVERAGE, MIN, MAX and COUNT. Use clear headers, consistent formats and data validation; check formulas before relying on results.","example":"If marks are in cells B2:B6, =AVERAGE(B2:B6) calculates their mean.","check":"Which spreadsheet function adds values in a range?","answer":"SUM."},
 {"title":"Digital safety and responsible use","notes":"Use unique passwords and a password manager where appropriate; enable multi-factor authentication; install updates; lock devices; and back up important files. Share only information necessary for a task. Respect copyright, privacy and institutional rules when using online content. Verify facts before forwarding messages.","example":"Before sharing a class spreadsheet, remove unnecessary personal information and confirm that recipients have permission to access it.","check":"What is the purpose of multi-factor authentication?","answer":"It adds another verification step beyond the password, reducing the risk of account takeover."}
],
"Competitive Examination Preparation": [
 {"title":"Build an exam syllabus map","notes":"Begin with the official notification and syllabus. Divide the syllabus into subjects, topics and subtopics. Record question patterns, marks, negative marking, eligibility, stages and dates from the official examining authority. Create a topic tracker with three states: not started, learning and revision. Do not rely on unofficial claims when an official notice is available.","example":"For an aptitude paper, create separate units for arithmetic, algebra, data interpretation and reasoning, then allocate weekly study sessions.","check":"What should be your primary source for exam pattern and eligibility?","answer":"The official notification and syllabus issued by the examining authority."},
 {"title":"Logical reasoning foundations","notes":"Reasoning questions test the ability to identify relationships and apply rules. For number or letter series, compare differences, ratios, alternating patterns and position changes. For syllogisms, use only the statements given; do not add outside assumptions. For arrangements, write constraints clearly and eliminate impossible cases systematically.","example":"Series 3, 6, 12, 24 follows multiplication by 2; the next term is 48.","check":"What is the next term: 5, 10, 20, 40, __?","answer":"80."},
 {"title":"General awareness and note-making","notes":"Use a balanced routine for polity, history, geography, economy, science and relevant current affairs. Make concise notes with definitions, dates, institutions, cause-effect relationships and examples. Separate stable static knowledge from time-sensitive facts. Verify current affairs using reliable and official sources and note the date of the information.","example":"For a constitutional topic, organise notes under meaning, relevant provisions, institution, function and one example.","check":"Why should current-affairs notes include a date?","answer":"Because facts, office holders, policies and events can change over time."},
 {"title":"Mock tests and error analysis","notes":"A mock test is useful only when followed by review. Classify errors as concept gap, calculation error, misreading, time pressure or guess. Relearn the underlying concept, solve similar questions and revisit the error after a few days. Track accuracy and time per question, not just total score.","example":"If repeated percentage errors occur, revise percentage conversion and solve a short targeted set before the next full mock.","check":"What should you do after identifying a repeated error?","answer":"Review the concept, practise similar questions and retest after a short interval."},
 {"title":"Revision and exam-day strategy","notes":"Use spaced revision: revisit material after increasing intervals rather than cramming once. Prepare a concise formula/fact sheet, sleep adequately and check exam instructions, venue and required documents. During the exam, allocate time by section, answer confident questions first and follow the official rules for negative marking.","example":"A weekly cycle can include new topics on weekdays, mixed revision on Saturday and a timed mock plus review on Sunday.","check":"What is spaced revision intended to improve?","answer":"Long-term retention and recall."}
],
"Business & HR Management": [
 {"title":"Principles of management","notes":"Management coordinates people and resources to achieve organisational objectives. Common functions are planning, organising, staffing, directing/leading and controlling. Planning sets objectives and actions; organising allocates roles and resources; leading guides people; controlling compares performance with standards and takes corrective action. Effective management balances results, people and ethical conduct.","example":"A training centre plans enrolment targets, assigns trainers and classrooms, conducts sessions, then reviews attendance and learner outcomes.","check":"Which management function compares actual performance with standards?","answer":"Controlling."},
 {"title":"Human-resource planning and job analysis","notes":"Human-resource planning forecasts the number and types of employees needed and compares this with available skills. Job analysis gathers information about tasks, responsibilities and required competencies. A job description explains duties and reporting relationships; a person specification describes qualifications, skills and experience. These documents support fair recruitment and performance expectations.","example":"A lab instructor job analysis may identify equipment handling, safety instruction, record keeping and learner assessment as core duties.","check":"What is the difference between a job description and person specification?","answer":"The job description describes the role; the person specification describes the candidate requirements."},
 {"title":"MIS and information quality","notes":"A Management Information System (MIS) collects, processes, stores and distributes information to support planning, monitoring and decisions. Useful information should be accurate, timely, relevant, complete and understandable. Data should be validated at entry, access should be controlled and reports should show their definitions and reporting period. Protect personal and confidential records.","example":"A monthly course dashboard may report enrolments, attendance, completion and assessment results, with each measure clearly defined.","check":"Name two qualities of useful management information.","answer":"Examples: accuracy, timeliness, relevance, completeness and clarity."},
 {"title":"Quality management and continuous improvement","notes":"Quality management focuses on consistently meeting requirements and improving processes. The Plan-Do-Check-Act (PDCA) cycle sets a target, tests a change, measures results and standardises or adjusts the process. Root-cause analysis looks beyond symptoms. A process map can reveal delays, repeated work and unclear responsibilities. Improvement should be based on evidence.","example":"If course certificates are delayed, map the approval steps, identify bottlenecks, test a revised workflow and measure turnaround time.","check":"What are the four stages of PDCA?","answer":"Plan, Do, Check, Act."},
 {"title":"Leadership, communication and decision-making","notes":"Leadership provides direction, builds trust and enables people to perform. Communication should be clear, audience-appropriate and two-way. Decisions can be structured by defining the problem, gathering evidence, identifying options, evaluating risks, choosing an option and reviewing the result. Record important decisions, owners and deadlines.","example":"A team decision log can record the issue, options considered, agreed action, responsible person and review date.","check":"Why should a decision be reviewed after implementation?","answer":"To check whether the intended outcome occurred and identify any corrective action."}
],
"Technical & Skill Development": [
 {"title":"Competency-based learning","notes":"A competency combines knowledge, practical skill and appropriate attitude to perform a task to a defined standard. Competency-based learning begins with an observable outcome, provides practice and assesses performance against clear criteria. Learning outcomes should use action verbs such as identify, demonstrate, operate, troubleshoot or evaluate.","example":"A learner outcome for spreadsheet training could be: create a worksheet, apply formulas and validate data accurately.","check":"What three broad elements are commonly combined in a competency?","answer":"Knowledge, skill and attitude."},
 {"title":"Workplace safety and professional practice","notes":"Before performing a practical task, identify hazards, assess risks and follow the applicable safety procedure. Use required protective equipment, maintain a clean work area and report unsafe conditions. Follow equipment manuals and institutional procedures; do not improvise with unfamiliar machinery. Professional practice also includes punctuality, teamwork, record keeping and respect.","example":"Before using a workshop tool, inspect its condition, confirm guards are in place and follow the instructor's safety briefing.","check":"What should a learner do if equipment appears damaged?","answer":"Stop using it, isolate/report it according to procedure and inform the responsible instructor or supervisor."},
 {"title":"Problem-solving and troubleshooting","notes":"A structured troubleshooting method is: describe the problem, gather observations, identify likely causes, test one cause at a time, apply a safe corrective action and verify the result. Record what changed. Avoid changing several variables at once because it becomes difficult to identify the cause. Escalate issues beyond your training or authority.","example":"If a computer will not connect to a network, check power and connection status, verify network selection, inspect the error message and follow approved support steps.","check":"Why is it useful to test one likely cause at a time?","answer":"It helps identify which change resolves the problem and avoids introducing additional faults."},
 {"title":"Digital productivity and documentation","notes":"Digital productivity includes organising files, using spreadsheets for records, preparing clear reports and collaborating securely. Use standard templates, version control and consistent naming. Document practical work with date, task, materials, steps, observations and outcome. Avoid storing sensitive information in unauthorised locations.","example":"A practical logbook entry should let another authorised person understand what was done and what result was observed.","check":"What details make a practical work log useful?","answer":"Date, task, materials/tools, steps, observations and outcome."},
 {"title":"Skill assessment and portfolio","notes":"A skills portfolio can include completed tasks, project evidence, work samples, assessment records and reflective notes. Assessment criteria should be shared before the task and focus on observable performance, safety, quality and consistency. Reflection identifies strengths, gaps and next learning goals. Do not claim a qualification or certification unless it is formally awarded by an authorised body.","example":"A learner portfolio may contain a project brief, photographs of permitted work, a checklist signed by an assessor and a short reflection.","check":"Why should assessment criteria be shared before a practical assessment?","answer":"So learners understand the expected standard and assessment remains transparent and fair."}
]
}

def course_cards(courses, premium=False):
    cols=st.columns(3)
    for i,item in enumerate(courses):
        name,desc,*rest=item
        with cols[i]:
            with st.container(border=True):
                st.markdown(f'<span class="ila-tag {"ila-premium" if premium else ""}">{"PREMIUM COURSE" if premium else "FREE COURSE"}</span>',unsafe_allow_html=True)
                st.markdown(f"### {name}")
                st.write(desc)
                lessons=rest[-1]
                with st.expander("View syllabus"):
                    for lesson in lessons: st.markdown(f"- {lesson}")
                material = COURSE_MATERIALS.get(name, [])
                with st.expander("📖 Read course materials and lesson notes"):
                    if material:
                        for lesson_no, lesson in enumerate(material, 1):
                            st.markdown(f"#### Lesson {lesson_no}: {lesson['title']}")
                            st.write(lesson['notes'])
                            st.info("Worked example: " + lesson['example'])
                            st.markdown("**Self-check:** " + lesson['check'])
                            with st.expander(f"Show answer — Lesson {lesson_no}"):
                                st.success(lesson['answer'])
                            if lesson_no != len(material): st.divider()
                    else:
                        st.info("Course materials are being prepared.")
                if premium:
                    plan_id=rest[0]
                    plan_catalog = st.session_state.get("ila_plan_catalog", {})
                    configured_plan = plan_catalog.get(plan_id, {}) if isinstance(plan_catalog, dict) else {}
                    if configured_plan:
                        amount = configured_plan.get("amount")
                        duration = configured_plan.get("duration_days")
                        if amount is not None:
                            st.markdown(f"**₹{int(amount)/100:,.0f}** <span style='color:#66758a;font-size:12px'>INR</span>", unsafe_allow_html=True)
                        if duration:
                            st.caption(f"Access duration: {int(duration)} days")
                    else:
                        st.caption("Course subscription · Price and duration are set by the administrator.")
                    st.caption("Sign in to securely subscribe. Razorpay checkout opens after the order is created.")
                    if st.button("Subscribe Now",key=f"ila_sub_{plan_id}",type="primary",use_container_width=True):
                        auth=st.session_state.get("imt_firebase_auth") or {}
                        token=auth.get("idToken") or auth.get("id_token") if isinstance(auth,dict) else None
                        if not token:
                            st.warning("Please sign in before subscribing.")
                        else:
                            try:
                                plan_resp=requests.get(f"{PAYMENT_API_BASE_URL}/plans",timeout=15)
                                if not plan_resp.ok:
                                    raise RuntimeError(f"Could not load subscription plans (HTTP {plan_resp.status_code}).")
                                plans=plan_resp.json()
                                st.session_state["ila_plan_catalog"] = plans
                                if plan_id not in plans:
                                    st.error(f"The plan '{plan_id}' is not configured in the payment service. Add it to SUBSCRIPTION_PLANS_JSON in the payment API environment before enabling this button.")
                                else:
                                    order_resp=requests.post(f"{PAYMENT_API_BASE_URL}/create-order",json={"plan_id":plan_id},headers={"Authorization":f"Bearer {token}"},timeout=25)
                                    if not order_resp.ok:
                                        try: detail=order_resp.json().get("detail",order_resp.text)
                                        except Exception: detail=order_resp.text
                                        raise RuntimeError(str(detail))
                                    checkout=order_resp.json().get("checkout_url")
                                    if checkout:
                                        st.session_state[f"ila_checkout_{plan_id}"] = checkout
                                        st.success("Your secure Razorpay checkout is ready.")
                                    else:
                                        raise RuntimeError("Payment service did not return a checkout URL.")
                            except Exception as exc:
                                st.error(f"Could not start subscription: {exc}")
                    checkout_url = st.session_state.get(f"ila_checkout_{plan_id}")
                    if checkout_url:
                        st.link_button("Open Razorpay Payment Gateway", checkout_url, type="primary", use_container_width=True)
                else:
                    st.success("Free access")
                    if st.button("Start Free Course",key=f"ila_free_{i}",use_container_width=True):
                        st.session_state["ila_current_course"]=name
                        st.success(f"You selected {name}. Open 'Read course materials and lesson notes' to study the lessons.")

if selected == "Learning Library":
    st.markdown('<div class="ila-section">Learning Library</div>',unsafe_allow_html=True)
    st.write("Explore organised learning paths, foundational lessons and structured study resources.")
    cols=st.columns(3)
    cards=[("Foundation Learning","Build core skills in mathematics, language, reasoning and digital literacy."),("Professional Learning","Develop management, HR, communication and workplace capabilities."),("Technical Learning","Explore technical concepts, practical skills and career-oriented learning.")]
    for col,(title,desc) in zip(cols,cards):
        with col:
            with st.container(border=True): st.markdown(f"### {title}"); st.write(desc)
    st.markdown("#### Featured free courses")
    course_cards(COURSES_FREE)
    st.divider()
    st.markdown("#### Explore More Learning Areas")
    extra_areas = [
        ("Spoken English & Communication", "Grammar, vocabulary, speaking confidence, presentations and professional communication."),
        ("Personality Development & Interview Skills", "Confidence building, group discussions, interview preparation, resume writing and workplace etiquette."),
        ("Computer Applications & Data Skills", "Advanced spreadsheets, presentations, data handling, online collaboration and digital productivity."),
        ("Government Exam General Studies", "Indian Constitution, history, geography, economy, science and current affairs for competitive examinations."),
        ("Teaching, Training & Instructional Skills", "Lesson planning, classroom communication, assessment methods and learner engagement."),
        ("Entrepreneurship & Business Basics", "Business planning, marketing fundamentals, customer service, finance basics and entrepreneurship."),
    ]
    area_cols = st.columns(3)
    for area_col, (area_title, area_desc) in zip(area_cols, extra_areas):
        with area_col:
            with st.container(border=True):
                st.markdown(f"### {area_title}")
                st.write(area_desc)
elif selected == "Daily Learning & Practice":
    st.markdown('<div class="ila-section">Daily Learning & Practice</div>',unsafe_allow_html=True)
    st.write("A daily study routine with short revision activities and practice questions.")
    with st.container(border=True):
        st.markdown("### Today's practice")
        q=st.radio("A product is purchased for ₹800 and sold for ₹920. What is the profit percentage?",["10%","12%","15%","20%"],index=None,key="ila_daily_q1")
        if st.button("Check answer",key="ila_check_daily"):
            if q=="15%": st.success("Correct. Profit = ₹120; profit percentage = 120 ÷ 800 × 100 = 15%.")
            elif q: st.error("Not quite. Try calculating profit divided by cost price, multiplied by 100.")
    st.markdown("### Daily study checklist")
    for item in ["Revise one topic","Solve 10 practice questions","Review mistakes","Read one short learning note"]: st.checkbox(item,key="ila_daily_"+item)
elif selected == "Free & Premium Courses":
    st.markdown('<div class="ila-section">Free Courses</div>',unsafe_allow_html=True)
    course_cards(COURSES_FREE)
    st.divider()
    st.markdown('<div class="ila-section">Premium Courses</div>',unsafe_allow_html=True)
    st.caption("Choose a course subscription. Monthly or annual duration and price are controlled by the configured course plan in the payment service.")
    course_cards(COURSES_PAID, premium=True)
elif selected == "Skill Development":
    st.markdown('<div class="ila-section">Skill Development</div>',unsafe_allow_html=True)
    skill_paths=[("Digital Productivity","Documents, spreadsheets, presentations, online collaboration and digital safety."),("Workplace Readiness","Communication, teamwork, problem solving, professional conduct and interview preparation."),("Technical Foundations","Core technical concepts, tools, practical learning and continuous improvement.")]
    cols=st.columns(3)
    for col,(title,desc) in zip(cols,skill_paths):
        with col:
            with st.container(border=True): st.markdown(f"### {title}"); st.write(desc); st.button("Explore learning path",key="skill_"+title,use_container_width=True)
    st.info("Course outlines are introductory. Detailed lesson files, videos and certificates should be added by the platform administrator before being advertised as available.")
elif selected == "Exam Preparation":
    st.markdown('<div class="ila-section">Exam Preparation Centre</div>',unsafe_allow_html=True)
    st.write("Prepare with structured topic plans, practice questions and revision routines.")
    cols=st.columns(3)
    for col,(title,desc) in zip(cols,[("Quantitative Aptitude","Arithmetic, data interpretation and numerical ability."),("Logical Reasoning","Series, coding-decoding, arrangements and analytical reasoning."),("General Awareness","Civics, economy, science, current affairs and general knowledge.")]):
        with col:
            with st.container(border=True): st.markdown(f"### {title}"); st.write(desc)
    st.markdown("### Additional exam preparation courses")
    exam_tracks = [
        ("MPSC & Maharashtra Government Exams", "Maharashtra-specific history, geography, polity, economy and current affairs."),
        ("ITI Principal & Skill Development Exams", "HRM, management, MIS, vocational education, skill development schemes and institutional administration."),
        ("Banking & Staff Selection Exams", "Numerical ability, reasoning, English language and general awareness."),
    ]
    exam_cols = st.columns(3)
    for exam_col, (exam_title, exam_desc) in zip(exam_cols, exam_tracks):
        with exam_col:
            with st.container(border=True):
                st.markdown(f"### {exam_title}")
                st.write(exam_desc)
    st.markdown("### Sample study plan")
    st.dataframe([{"Day":"Monday","Focus":"Quantitative Aptitude","Activity":"Concepts + 20 questions"},{"Day":"Tuesday","Focus":"Logical Reasoning","Activity":"Concepts + 20 questions"},{"Day":"Wednesday","Focus":"General Awareness","Activity":"Reading + revision"},{"Day":"Thursday","Focus":"Quantitative Aptitude","Activity":"Timed practice"},{"Day":"Friday","Focus":"Mixed Practice","Activity":"Mini mock test"}],use_container_width=True,hide_index=True)
else:
    st.markdown('<div class="ila-section">Education News & Updates</div>',unsafe_allow_html=True)
    st.write("Announcements about courses, learning resources, examination schedules and skill-development opportunities.")
    with st.container(border=True):
        st.markdown("### Platform announcements")
        st.info("New course announcements and verified education updates will appear here when published by the administrator.")
        st.markdown("### Learning reminders")
        st.write("Check your course syllabus regularly, revise completed lessons and complete practice activities to strengthen retention.")

st.divider()
st.caption("Incredible Learning Academy · Educational content and skill development")
