CUSTOM_SAMPLE = """Build RatioLab, a polished responsive recipe-scaling studio, not a store or generic record manager.
Use the AI-authored custom web profile. A user enters an ingredient name, a positive decimal quantity,
original servings and target servings (positive integers, 1 to 100), then scales that ingredient.
The Python API computes quantity * target_servings / original_servings, rounded to 2 decimals.
Example: flour, 125 grams, 4 original servings and 6 target servings returns 187.5 grams.
Show a clear result card and persist only the most recent successful calculation; restore it on reload.
Reject empty names, zero/negative/non-finite quantities and invalid servings, preserving the previous result.
Provide a responsive violet/cream interface with labelled inputs, visible errors and keyboard support.
Keep this compact: one page, four requirements, no seed data, no accounts, external services or downloads.
Use POST api/scale for calculation and GET api/state for the last result; URL-encoded forms.
Python domain.handle returns JSON payloads; use relative browser fetch URLs. Human review approves the plan.
"""

CAR_WASH_SAMPLE = """Build ShineFlow, a friendly local car-wash booking and operations web application.
Use the general application profile, a teal theme, a responsive dashboard and three navigable pages.
Services cards: required name, description and numeric price in SAR from 0 to 2000.
Wash Bays cards: required name and description.
Bookings Kanban: exactly eight fields: required customer_name (text/display title), vehicle_plate (text),
service (reference to Services), bay (reference to Wash Bays), date (ISO date),
time (choice 09:00, 10:00, 11:00, 12:00, 13:00, 14:00),
status (choice Booked, Washing, Ready, Collected, Cancelled), and optional notes (longtext).
Group the board by status with working status dropdowns, not drag-and-drop.
Reject duplicate bay+date+time combinations, including cancelled rows until deleted.
Do not add any other uniqueness rules. Block deleting services or bays referenced by bookings.
Provide real create/edit/delete with confirmation, search, one active service/bay/status filter,
sorting, counters, CSV export and JSON persistence across requests.
The dashboard shows counts and up to three recent records per collection, with links to full pages.
Use readable forms, helpful empty/error states and a responsive JavaScript frontend with a real
standard-library Python WSGI backend. All collections start with no seed records.
This is a single-user local prototype. No accounts, payments, SMS, uploads, external APIs,
duration-overlap detection, computed invoices, real-time multi-user sync or production hosting.
Quality must run actual isolated acceptance tests before final guides, website preview and source ZIP.
"""

BOOKING_SAMPLE = """Build StudioBook, a local appointment-booking web application, NOT a game store.
Use the general application profile, a teal theme, an overview dashboard and two distinct navigable pages.
Services: required name, description, and numeric price from 0 to 5000; display as service cards.
Appointments: required customer name, reference to an existing service, date, time choice (09:00, 10:00, 11:00),
and status choice (Booked, Completed, Cancelled). Display appointments as a date-grouped agenda.
Reject duplicate service+date+time combinations on the server (including cancelled rows until deleted).
Create/edit/delete both collections; prevent deletion of services referenced by appointments.
Support search, status/service filters, sorting, CSV export, server validation and JSON persistence.
Use real local Python backend and JavaScript frontend with responsive forms, friendly empty/error states.
No login, real payment, notifications, external APIs, interval overlap rules or production deployment.
Include independent acceptance tests and final guides after Quality passes. Prefer no seed records.
"""

TEAM_SAMPLE = """Build LaunchDesk, a local multi-project Kanban web application, NOT a game store.
Use the general application profile, a violet theme, an overview dashboard and two distinct navigable pages.
Projects: required name and description; display as project cards.
Tasks: required title, reference to a project, status choice (Backlog, In progress, Done),
priority choice (Low, Normal, High), optional due date, and optional notes.
Display tasks as a Kanban board grouped by status with working status selectors, not drag-and-drop.
Create/edit/delete projects/tasks; reject unknown project IDs and block deleting projects that still have tasks.
Support search, project/priority/status filters, sorting, CSV export, counters and JSON persistence.
Use responsive JavaScript frontend and a real standard-library Python WSGI backend with independent tests.
This is a single-user prototype with no login, collaboration sync, external APIs or production hosting.
Prefer no seed records. Produce final guides only after actual Quality tests pass.
"""

WEB_SAMPLE = """Build StudyBoard, a complete local university task-manager web prototype using Python standard library only.
Use a WSGI application in app.py, server-rendered HTML forms, polished responsive inline CSS, and JSON persistence.
Required behavior:
1. Create tasks with a nonempty title, course, and priority (low, normal, high).
2. List tasks with stable numeric IDs. Edit a task, mark it completed or active, and delete it.
3. Search by title or course and filter all, active, or completed tasks.
4. Show total, active, and completed counters. Persist JSON data across requests and never reuse deleted task IDs.
5. Export tasks as CSV. Reject empty titles and unknown IDs without changing other tasks.
Include pytest acceptance tests using temporary storage and WSGI requests, covering every requirement.
No accounts, external services, JavaScript, or runtime package downloads. Clearly document these prototype limits.
"""

STORE_SAMPLE = """Build GameVault, a real interactive local game-store web application using the storefront profile.
Use a standard-library Python WSGI JSON API, JavaScript frontend, separate CSS and original local abstract SVG covers.
REQ-001: Deliver a responsive premium dark storefront with 4-8 fictional games, product cards, SAR prices and original covers.
REQ-002: Search title/description, filter by platform and genre, and sort prices ascending/descending or titles.
REQ-003: Open an accessible product details dialog with description, platform, genre, stock and price.
REQ-004: Add games to the cart, change quantities and remove items; calculate integer-cent totals on the server.
REQ-005: Toggle favourites and filter the favourite collection; keep favourites and cart across page reloads.
REQ-006: Reject invalid quantities, unknown IDs, unavailable stock and empty checkout names without mutating valid data.
REQ-007: Confirm DEMO checkout with a fictional name, decrement stock, clear cart and preserve order history with increasing IDs.
REQ-008: Clearly state no real payment or delivery; support mobile, keyboard navigation, empty/loading/error states, and no external dependencies.
Persist demo state in JSON. Include independent pytest acceptance tests using temporary storage and actual WSGI requests.
Use the reviewed interactive scaffold and explicitly explain AI-selected branding/products versus reviewed implementation.
No accounts, real payment, external services or production deployment. Final guides require passing executed Quality checks.
"""
