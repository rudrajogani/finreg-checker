# FinReg Checker

Checks a financial brochure (PDF or Word .docx) against selected FINRA and SEC rules and writes a Word report.
Each quoted problem has its page and the regulation it breaks. It is an aid for a reviewer, not legal advice.

## Run it

1. Copy `.env.example` to `.env` and add your AI key.
2. Start Docker Desktop, then:

```powershell
docker compose up -d --build
```

3. Open http://127.0.0.1:8100 (API docs: http://127.0.0.1:8100/docs).

Stop it with `docker compose stop`. Your data is kept.

## How it works

![Architecture of the FinReg Checker](docs/architecture.png)

| Part   | Job                                                                                    |
| ------ | -------------------------------------------------------------------------------------- |
| api    | Checks the upload, saves it, creates a job, answers at once with a job id              |
| redis  | Carries "please do job X" to the worker                                                |
| worker | Reads the document, finds regulations, asks the AI, verifies quotes, writes the report |
| db     | Regulations with embeddings, and the state and result of every job                     |

| Request                   | Result                                             |
| ------------------------- | -------------------------------------------------- |
| `POST /checks`            | 202 and a job id                                   |
| `GET /checks/{id}`        | queued, running, done or failed, with the findings |
| `GET /checks/{id}/report` | The Word report                                    |
| `GET /search?q=...`       | Matching regulation paragraphs                     |
| `GET /health`             | Are the database and queue reachable?              |

## When something goes wrong

- **Worker killed during a job:** when a worker starts, it queues unfinished jobs again.
- **Same job delivered twice:** a database lock and the job status stop the AI being paid twice.
- **Queue down:** the upload gets a 503 error, and the job is marked failed.
- **AI limit reached:** the verdict is INCOMPLETE, never PASS.

## Accuracy

See [docs/results.md](docs/results.md). The sample is small and invented.

## Not done yet

- Login and separate customers. Until then, every port is open on this computer only.
- Deleting old uploads and reports automatically.
- The document text is sent to the AI provider. To keep it inside a customer's cloud, point `LLM_BASE_URL`
  at a model hosted there; the API format is the same.
- Text inside pictures. Scanned pages and large pictures are listed as not checked, so such a document never gets PASS.
  An unfinished Tesseract version is in `experiments/ocr_draft`.

## Tests

```powershell
.venv\Scripts\python -m pytest
```
