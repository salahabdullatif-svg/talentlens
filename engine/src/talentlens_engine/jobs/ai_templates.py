"""Built-in job templates for AI application development, data science and related roles.

A separate set from the five sample jobs, so the demo and the evaluation stay as they
are. Each template is a complete, valid profile: weights sum to 100 and every must-have
carries a structured check that stage 1 applies in code. Titles carry English and
Arabic so a team can search for either; the text stays neutral and free of proxy terms.
"""

from __future__ import annotations

from ..search.query import Filters, LanguageReq
from .profile import JobProfile
from .samples import B2, _c

BACHELOR = 4


def _years(n: float, weight: int, label: str | None = None, must: bool = True):
    return _c(
        "experience", "experience", label or f"{n:g}+ years in the field", weight,
        must=must, check=Filters(min_years=n),
    )  # fmt: skip


def _english(weight: int = 5):
    return _c(
        "english", "language", "Working English (B2 or above)", weight,
        check=Filters(languages=[LanguageReq(code="en", min_level=B2)]),
    )  # fmt: skip


def _degree(weight: int, label: str = "Degree in a quantitative or computing field"):
    return _c("degree", "education", label, weight, check=Filters(education_min=BACHELOR))


def _skill(id, label, weight, skills, must=False, all_=False, desc=""):
    check = Filters(skills_all=skills) if all_ else Filters(skills_any=skills)
    return _c(id, "skill", label, weight, must=must, check=check, desc=desc)


def _competency(id, label, weight, indicators):
    return _c(id, "competency", label, weight, indicators=indicators, trainable=True)


AI_JOBS: list[JobProfile] = [
    JobProfile(
        title="AI Application Developer — مطوّر تطبيقات الذكاء الاصطناعي",
        purpose="Build and ship product features powered by large language models, "
        "from the user interface to the model calls behind it.",
        responsibilities=[
            "Design and build LLM-powered features end to end",
            "Write prompts, tool definitions and structured outputs",
            "Integrate model APIs into web or mobile back ends",
            "Measure quality with evaluations and fix regressions",
            "Control latency and cost with caching and model choice",
        ],
        employment_type="Full-time",
        min_years=2,
        ideal_years=5,
        roles=["ai_engineer", "full_stack_developer", "software_engineer"],
        criteria=[
            _years(2, 10, "2+ years building software"),
            _skill(
                "python",
                "Python or TypeScript",
                15,
                ["python", "typescript", "javascript"],
                must=True,
            ),
            _skill(
                "llm",
                "Building with LLM APIs",
                20,
                ["llm", "generative_ai", "prompt_engineering"],
                must=True,
            ),
            _skill("rag", "RAG and vector search", 10, ["rag", "vector_databases"]),
            _skill(
                "agents", "Agents, tool use and frameworks", 10, ["ai_agents", "llm_frameworks"]
            ),
            _skill("backend", "APIs and back-end services", 10, ["rest_api", "flask", "nodejs"]),
            _skill("frontend", "Front-end development", 5, ["react", "typescript"]),
            _skill("evals", "Evaluating model output", 5, ["model_evaluation"]),
            _skill(
                "cloud", "Containers and cloud deployment", 5, ["docker", "aws", "azure", "gcp"]
            ),
            _english(5),
            _competency(
                "product",
                "Ships user-facing features",
                5,
                ["shipped to production", "worked with designers or product"],
            ),
        ],
    ),
    JobProfile(
        title="AI Engineer — مهندس ذكاء اصطناعي",
        purpose="Turn models into reliable services: prompts, retrieval, evaluation, "
        "monitoring and safe deployment for internal and customer-facing use.",
        responsibilities=[
            "Build services around foundation models",
            "Design retrieval pipelines over company documents",
            "Set up evaluation sets and automated quality checks",
            "Deploy, monitor and improve models in production",
        ],
        employment_type="Full-time",
        min_years=3,
        ideal_years=6,
        roles=["ai_engineer", "ml_engineer", "llm_engineer"],
        criteria=[
            _years(3, 10, "3+ years in software or machine learning"),
            _skill("python", "Strong Python", 15, ["python"], must=True),
            _skill("llm", "LLMs and generative AI", 20, ["llm", "generative_ai"], must=True),
            _skill("ml", "Machine learning foundations", 10, ["machine_learning", "deep_learning"]),
            _skill("rag", "Retrieval and vector databases", 10, ["rag", "vector_databases"]),
            _skill("evals", "Model evaluation", 10, ["model_evaluation"]),
            _skill("mlops", "Deployment and monitoring", 10, ["mlops", "docker", "kubernetes"]),
            _skill("cloud", "Cloud platforms", 5, ["aws", "azure", "gcp"]),
            _english(5),
            _competency(
                "ownership",
                "Owns systems in production",
                5,
                ["on-call or incident handling", "measured impact after launch"],
            ),
        ],
    ),
    JobProfile(
        title="Generative AI / LLM Engineer (RAG & Agents) — مهندس ذكاء توليدي",
        purpose="Design retrieval-augmented and agentic systems that answer from company "
        "knowledge with citations, use tools safely and stay within budget.",
        responsibilities=[
            "Build RAG pipelines: chunking, embeddings, hybrid search, reranking",
            "Build agents with tool calling and guardrails",
            "Defend against prompt injection and data leakage",
            "Run evaluations for groundedness and accuracy",
        ],
        employment_type="Full-time",
        min_years=2,
        ideal_years=5,
        roles=["llm_engineer", "ai_engineer", "nlp_engineer"],
        criteria=[
            _years(2, 10),
            _skill(
                "llm", "LLM application engineering", 20, ["llm", "prompt_engineering"], must=True
            ),
            _skill("rag", "Retrieval-augmented generation", 15, ["rag"], must=True),
            _skill("vectors", "Vector databases and embeddings", 10, ["vector_databases"]),
            _skill("agents", "Agents and tool use", 10, ["ai_agents"]),
            _skill("frameworks", "LLM frameworks", 5, ["llm_frameworks"]),
            _skill("python", "Python", 10, ["python"]),
            _skill("evals", "Evaluation of LLM systems", 10, ["model_evaluation"]),
            _skill(
                "security",
                "AI security and data protection",
                5,
                ["cybersecurity", "data_protection", "responsible_ai"],
            ),
            _english(5),
        ],
    ),
    JobProfile(
        title="Machine Learning Engineer — مهندس تعلّم الآلة",
        purpose="Train, tune and serve machine-learning models that improve core products.",
        responsibilities=[
            "Build training pipelines and features",
            "Train and tune classical and deep-learning models",
            "Serve models with low latency and monitor drift",
            "Work with data scientists to move models to production",
        ],
        employment_type="Full-time",
        min_years=3,
        ideal_years=6,
        roles=["ml_engineer", "ai_engineer", "data_scientist"],
        criteria=[
            _years(3, 10),
            _skill("ml", "Machine learning", 20, ["machine_learning"], must=True),
            _skill("python", "Python", 10, ["python"], must=True),
            _skill("dl", "Deep learning frameworks", 15, ["deep_learning"]),
            _skill("mlops", "MLOps and model serving", 15, ["mlops"]),
            _skill("data", "Data processing at scale", 10, ["spark", "sql", "etl"]),
            _skill("math", "Mathematics and statistics", 5, ["mathematics", "statistics"]),
            _skill("cloud", "Cloud and containers", 5, ["aws", "azure", "gcp", "docker"]),
            _degree(5),
            _english(5),
        ],
    ),
    JobProfile(
        title="MLOps Engineer — مهندس عمليات تعلّم الآلة",
        purpose="Build the platform that trains, deploys, monitors and governs models.",
        responsibilities=[
            "Automate training and deployment pipelines",
            "Run model registries, feature stores and serving",
            "Monitor quality, drift, cost and GPU usage",
            "Keep environments reproducible and secure",
        ],
        employment_type="Full-time",
        min_years=3,
        ideal_years=6,
        roles=["mlops_engineer", "devops_engineer", "ml_engineer"],
        criteria=[
            _years(3, 10),
            _skill("mlops", "MLOps tooling", 20, ["mlops"], must=True),
            _skill("containers", "Docker and Kubernetes", 15, ["docker", "kubernetes"], must=True),
            _skill("cicd", "CI/CD and infrastructure as code", 15, ["ci_cd", "terraform"]),
            _skill("cloud", "Cloud ML platforms", 10, ["aws", "azure", "gcp"]),
            _skill("python", "Python", 10, ["python"]),
            _skill("ml", "Understanding of ML workflows", 5, ["machine_learning"]),
            _skill("gpu", "GPU computing", 5, ["gpu_computing"]),
            _skill("linux", "Linux", 5, ["linux"]),
            _english(5),
        ],
    ),
    JobProfile(
        title="Data Scientist — عالم بيانات",
        purpose="Answer business questions with data: build models, run experiments and "
        "explain results clearly to decision makers.",
        responsibilities=[
            "Explore data and build predictive models",
            "Design and analyse experiments and A/B tests",
            "Communicate findings with clear visualizations",
            "Work with engineers to put models into use",
        ],
        employment_type="Full-time",
        min_years=2,
        ideal_years=5,
        roles=["data_scientist", "statistician", "ml_engineer"],
        criteria=[
            _years(2, 10),
            _skill("ml", "Machine learning", 15, ["machine_learning"], must=True),
            _skill("stats", "Statistics", 15, ["statistics"], must=True),
            _skill("code", "Python or R", 10, ["python", "r"]),
            _skill("sql", "SQL", 10, ["sql"]),
            _skill("experiments", "Experimentation and A/B testing", 10, ["experimentation"]),
            _skill("viz", "Data visualization", 5, ["data_visualization", "tableau", "power_bi"]),
            _skill("analysis", "Data analysis", 5, ["data_analysis"]),
            _degree(10),
            _english(5),
            _competency(
                "storytelling",
                "Explains results to non-specialists",
                5,
                ["presented to leadership", "wrote decision memos"],
            ),
        ],
    ),
    JobProfile(
        title="NLP Engineer (Arabic & English) — مهندس معالجة اللغات الطبيعية",
        language="en",
        purpose="Build language technology for Arabic and English text: classification, "
        "extraction, search and language-model applications.",
        responsibilities=[
            "Build text classification, entity extraction and search",
            "Adapt and evaluate language models for Arabic dialects and MSA",
            "Prepare and label text datasets",
            "Measure quality per language and per dialect",
        ],
        employment_type="Full-time",
        min_years=2,
        ideal_years=5,
        roles=["nlp_engineer", "llm_engineer", "data_scientist"],
        criteria=[
            _years(2, 10),
            _skill("nlp", "Natural language processing", 20, ["nlp"], must=True),
            _skill("arabic_nlp", "Arabic NLP", 15, ["arabic_nlp"]),
            _skill("llm", "Language models", 10, ["llm", "fine_tuning"]),
            _skill("dl", "Deep learning", 5, ["deep_learning"]),
            _skill("python", "Python", 10, ["python"], must=True),
            _skill("labeling", "Dataset creation and labelling", 5, ["data_labeling"]),
            _skill("evals", "Model evaluation", 5, ["model_evaluation"]),
            _c(
                "arabic",
                "language",
                "Arabic (B2 or above)",
                10,
                check=Filters(languages=[LanguageReq(code="ar", min_level=B2)]),
            ),  # fmt: skip
            _english(10),
        ],
    ),
    JobProfile(
        title="Computer Vision Engineer — مهندس رؤية حاسوبية",
        purpose="Build vision models for detection, recognition and document understanding.",
        responsibilities=[
            "Train detection, segmentation and OCR models",
            "Optimise models for edge or GPU inference",
            "Build data pipelines and annotation workflows",
            "Evaluate accuracy on real-world images",
        ],
        employment_type="Full-time",
        min_years=2,
        ideal_years=5,
        roles=["computer_vision_engineer", "ml_engineer"],
        criteria=[
            _years(2, 10),
            _skill("cv", "Computer vision", 25, ["computer_vision"], must=True),
            _skill("dl", "Deep learning", 15, ["deep_learning"], must=True),
            _skill("python", "Python", 10, ["python"]),
            _skill("cpp", "C++ for performance", 5, ["cpp"]),
            _skill("gpu", "GPU computing and optimisation", 10, ["gpu_computing"]),
            _skill("labeling", "Annotation workflows", 5, ["data_labeling"]),
            _skill("mlops", "Model deployment", 10, ["mlops", "docker"]),
            _degree(5),
            _english(5),
        ],
    ),
    JobProfile(
        title="Data Engineer (AI Platforms) — مهندس بيانات لمنصات الذكاء الاصطناعي",
        purpose="Build the data pipelines and stores that feed analytics, machine learning "
        "and retrieval systems.",
        responsibilities=[
            "Build batch and streaming pipelines",
            "Model data in the warehouse and lakehouse",
            "Prepare clean datasets and embeddings for ML and RAG",
            "Own data quality, lineage and access controls",
        ],
        employment_type="Full-time",
        min_years=3,
        ideal_years=6,
        roles=["data_engineer", "analytics_engineer"],
        criteria=[
            _years(3, 10),
            _skill("sql", "SQL", 15, ["sql"], must=True),
            _skill("python", "Python", 10, ["python"], must=True),
            _skill("pipelines", "ETL and orchestration", 15, ["etl", "airflow", "dbt"]),
            _skill("bigdata", "Spark or Kafka", 15, ["spark", "kafka"]),
            _skill("warehouse", "Data warehousing", 10, ["data_warehousing"]),
            _skill("vectors", "Vector stores for AI", 10, ["vector_databases", "rag"]),
            _skill("cloud", "Cloud data platforms", 10, ["aws", "azure", "gcp"]),
            _english(5),
        ],
    ),
    JobProfile(
        title="Data Analyst — محلّل بيانات",
        purpose="Turn data into dashboards and insights that teams use every week.",
        responsibilities=[
            "Build and maintain dashboards and reports",
            "Write SQL to answer business questions",
            "Track KPIs and explain changes",
            "Use AI tools to speed up analysis responsibly",
        ],
        employment_type="Full-time",
        min_years=1,
        ideal_years=3,
        roles=["data_analyst", "bi_analyst"],
        criteria=[
            _years(1, 10, "1+ year in analysis"),
            _skill("sql", "SQL", 20, ["sql"], must=True),
            _skill("bi", "BI tools", 15, ["power_bi", "tableau"]),
            _skill("analysis", "Data analysis", 15, ["data_analysis"]),
            _skill("code", "Python or R", 10, ["python", "r"]),
            _skill("stats", "Statistics", 10, ["statistics"]),
            _skill("viz", "Data visualization", 5, ["data_visualization"]),
            _english(5),
            _competency(
                "communication",
                "Communicates insights clearly",
                10,
                ["presented findings", "wrote reports for managers"],
            ),
        ],
    ),
    JobProfile(
        title="AI Research Scientist — باحث في الذكاء الاصطناعي",
        purpose="Advance model capability for our products through research that ships.",
        responsibilities=[
            "Run research on training, fine-tuning and evaluation methods",
            "Prototype new model architectures and techniques",
            "Publish or share results internally",
            "Transfer research into product teams",
        ],
        employment_type="Full-time",
        min_years=3,
        ideal_years=6,
        roles=["ai_research_scientist", "data_scientist", "ml_engineer"],
        criteria=[
            _years(3, 10, "3+ years in research or applied ML"),
            _c(
                "degree",
                "education",
                "Master's or doctorate in a relevant field",
                15,
                must=True,
                check=Filters(education_min=5),
            ),  # fmt: skip
            _skill("research", "Machine learning research", 20, ["ml_research"]),
            _skill("dl", "Deep learning", 15, ["deep_learning"], must=True),
            _skill("math", "Mathematics", 10, ["mathematics", "statistics"]),
            _skill(
                "llm",
                "Language models and fine-tuning",
                10,
                ["llm", "fine_tuning", "reinforcement_learning"],
            ),
            _skill("python", "Python", 5, ["python"]),
            _skill("evals", "Rigorous evaluation", 5, ["model_evaluation"]),
            _english(10),
        ],
    ),
    JobProfile(
        title="AI Product Manager — مدير منتجات الذكاء الاصطناعي",
        purpose="Decide what AI features to build, define success, and lead them to launch.",
        responsibilities=[
            "Find problems where AI adds real value",
            "Write requirements, success metrics and evaluation criteria",
            "Work with engineers, designers and data scientists",
            "Manage risk, cost and responsible-AI reviews",
        ],
        employment_type="Full-time",
        min_years=4,
        ideal_years=7,
        roles=["ai_product_manager", "project_manager"],
        criteria=[
            _years(4, 15, "4+ years in product or technical roles"),
            _skill(
                "genai",
                "Understanding of generative AI",
                15,
                ["generative_ai", "llm", "machine_learning"],
                must=True,
            ),
            _skill("pm", "Product and delivery methods", 15, ["agile", "project_management"]),
            _skill(
                "experiments", "Metrics and experiments", 10, ["experimentation", "data_analysis"]
            ),
            _skill("responsible", "Responsible AI", 10, ["responsible_ai"]),
            _skill("strategy", "Product strategy", 10, ["strategy"]),
            _english(5),
            _competency(
                "stakeholders",
                "Leads cross-functional teams",
                10,
                ["led a launch across teams", "aligned stakeholders"],
            ),
            _competency(
                "communication",
                "Clear written communication",
                10,
                ["wrote product specs", "presented roadmaps"],
            ),
        ],
    ),
    JobProfile(
        title="AI Solutions Architect — مهندس حلول الذكاء الاصطناعي",
        purpose="Design AI solutions for clients and internal teams, from architecture to "
        "cost and security review.",
        responsibilities=[
            "Design reference architectures for LLM and ML systems",
            "Advise on models, retrieval, data and integration",
            "Review security, privacy and cost",
            "Lead proofs of concept with clients",
        ],
        employment_type="Full-time",
        min_years=5,
        ideal_years=8,
        roles=["ai_solutions_architect", "cloud_engineer", "ai_engineer"],
        criteria=[
            _years(5, 10),
            _skill("cloud", "Cloud architecture", 15, ["aws", "azure", "gcp"], must=True),
            _skill(
                "genai",
                "Generative AI and LLM systems",
                20,
                ["llm", "generative_ai", "rag"],
                must=True,
            ),
            _skill("ml", "Machine learning", 10, ["machine_learning"]),
            _skill("integration", "APIs and integration", 10, ["rest_api"]),
            _skill(
                "security", "Security and data protection", 10, ["cybersecurity", "data_protection"]
            ),
            _skill("mlops", "Deployment and operations", 5, ["mlops", "kubernetes"]),
            _english(10),
            _competency(
                "advisory",
                "Advises clients and leaders",
                10,
                ["ran client workshops", "wrote solution proposals"],
            ),
        ],
    ),
    JobProfile(
        title="Responsible AI & Governance Specialist — أخصائي حوكمة الذكاء الاصطناعي",
        purpose="Make sure AI systems are fair, transparent, secure and compliant with "
        "the laws and standards that apply to them.",
        responsibilities=[
            "Run AI risk and impact assessments",
            "Set policies for data use, fairness and human oversight",
            "Track regulation and standards (EU AI Act, ISO 42001, NIST AI RMF)",
            "Audit models and train teams",
        ],
        employment_type="Full-time",
        min_years=3,
        ideal_years=6,
        roles=["ai_governance_specialist", "compliance_officer"],
        criteria=[
            _years(3, 10, "3+ years in risk, compliance or AI"),
            _skill("rai", "Responsible AI and governance", 25, ["responsible_ai"], must=True),
            _skill("privacy", "Data protection", 15, ["data_protection"]),
            _skill("ml", "Working knowledge of machine learning", 10, ["machine_learning", "llm"]),
            _skill(
                "evals",
                "Model evaluation and fairness testing",
                10,
                ["model_evaluation", "statistics"],
            ),
            _skill("security", "Security standards", 5, ["iso27001", "cybersecurity"]),
            _english(10),
            _competency(
                "policy",
                "Writes clear policies",
                10,
                ["wrote AI or data policies", "ran trainings"],
            ),
            _competency(
                "influence",
                "Works with legal and engineering",
                5,
                ["advised product teams", "led reviews"],
            ),
        ],
    ),
]
