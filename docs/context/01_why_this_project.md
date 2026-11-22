# Why this project

## Who Raul is

- AI and automation engineer. MSc Data Science from FAU Erlangen-Nuremberg. Lives in Nuremberg, does not speak German.
- Production experience at a Munich health-tech startup (working student): n8n agentic workflows, LLM integrations, RAG systems, Zoho CRM, Python, REST APIs, GDPR-compliant data pipelines, computer vision. Deep hands-on experience with the Anthropic API.
- Builds production systems, not prototypes. His instinct is to automate and ship fast. He thinks in systems (what moves data, what triggers what, where the bottleneck is). He gets stuck when he has no clear next action, and he learns by building.
- Works under real constraints: time, capital, geography. One person, minimal tooling.
- Wants to achieve big things. He is looking for either a one-person startup or a strong project for job outreach.

## How the project came about

1. Raul first asked for a feasibility check of a camera-resistant content-protection idea. The honest answer: physics makes it impossible to stop a camera from copying what an eye can see, and the field is crowded, so only attribution (forensic watermarking) is worth anything.
2. He then asked what he should build as a one-person business. Each direction was dropped:
   - Local AI-visibility audits (his product MapTheModel): crowded, and its real value is its measurement rigor, not its features.
   - German tax-firm receipt chasing.
   - Letter-reading apps for expats.
   - A residence-permit assistant.
   - Trucking detention recovery.
   - A "sovereign" EU AI developer tool (data never goes to US companies).
3. He had already written to CTOs and HR contacts for jobs. He decided to use a project as outreach material instead of a plain application.
4. He picked GeneralMind (Berlin, AI for supply-chain paperwork). They had already rejected his application because they did not have time for candidates. The idea: build something around a problem they say they are solving, and send it.
5. From their website the assistant proposed a prototype for the exception path of PO confirmations. Raul asked for a complete software-engineering setup (spec-driven, guardrails, AGENTS.md and CLAUDE.md, VS Code, version control, OpenRouter, whether to use n8n). That became the repo skeleton.
6. Raul then said the idea has to be his, not the assistant's, and that he needs to understand the whole process. After studying GeneralMind's integrations page and the problem in detail, he chose the exception problem, the suggest-and-accept feedback loop, and a monitoring system. The spec was updated to v1.1 with these.

## Why this project makes sense

- It targets the part of GeneralMind's problem that is still hard: the share of confirmation lines that still need a person. Their public case study reports about 81% of lines booked with zero edits.
- It shows the skills their Senior AI Engineer job ad asks for: an evaluation harness, regression tests, human-in-the-loop review, and thinking in failure modes such as hallucinations and silent drift.
- It is reusable. Every company in order processing, accounts-payable automation or document AI has the same exception problem. The same repo works as a portfolio piece for all of them.

## What success means

1. A working demo on 20 hand-written golden cases plus about 200 generated cases.
2. An honest evaluation report with real numbers, including failures.
3. A 2-minute screen recording.
4. A short message sent to the right person with the repo and the report.

Getting an interview is the goal. A perfect product is not. Do not expect GeneralMind to reply because of it. The repo is valuable either way.

## Constraints

- About 48 to 50 hours of full focus. The spec plans about 34 hours of build work and leaves the rest for debugging and reading every diff.
- Synthetic data only. No real company documents. No GeneralMind name, logo or design in the product.
- One person. The agent only drafts and never sends email or writes to a real system.

## Ownership

Raul asked that the thinking be his. What is his: choosing the exception problem, the idea that the agent shows a pre-filled suggestion from similar past cases and the human just presses Accept, the two date scenarios (a date change and a date format), the maximum-delay idea, and the monitoring system. What he still has to write himself: the 20 golden cases, the routing rules, and each day's DEVLOG entry. He should be able to explain any line of code in an interview.
