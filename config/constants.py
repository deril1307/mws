ALLOWED_EXTENSIONS = {'jpg', 'jpeg', 'png', 'xlsx', 'xls', 'pdf', 'doc', 'docx'}

DEFAULT_STEP_DESCRIPTIONS = [
    "Incoming Record",
    "Functional Test",
    "Fault Isolation",
    "Disassembly",
    "Cleaning",
    "Check",
    "Assembly",
    "Functional Test",
    "FOD Control",
    "Final Inspection",
]


def _build_default_steps():
    """Generate fresh default step templates for a job type."""
    return [
        {
            "no": index + 1,
            "description": description,
            "details": [],
            "status": "pending",
            "completedBy": "",
            "completedDate": "",
            "man": "",
            "hours": "",
            "tech": "",
            "insp": "",
        }
        for index, description in enumerate(DEFAULT_STEP_DESCRIPTIONS)
    ]


JOB_STEPS_TEMPLATES = {
    job_type: _build_default_steps()
    for job_type in ("F.Test", "Repair", "Overhaul", "IRAN", "Recharging")
}

VALID_SIGN_TYPES = {"prepared", "approved", "verified"}

TEMPLATE_SEARCH_PATHS = [
    "templates",
    "templates/shared",
    "templates/auth",
    "templates/admin",
    "templates/mechanic",
    "templates/quality",
    "templates/mws",
    "templates/profile",
    "templates/components",
]
