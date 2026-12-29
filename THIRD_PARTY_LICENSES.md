# Third-party dependencies and their licenses

Everything in this package is installed from public PyPI / npm registries at the exact
versions pinned in `solution/backend/requirements.txt`, `starter/backend/requirements.txt`,
`verifier/requirements.txt`, `requirements.lock` and `*/frontend/package-lock.json`.
No third-party source code was vendored or copied into this repository.

## Python (runtime + tests)

| Package | Version | License |
|---|---|---|
| fastapi | 0.168.5 | MIT |
| starlette | 1.11.2 | BSD-3-Clause |
| pydantic / pydantic-core | 2.14.4 / 2.50.5 | MIT |
| uvicorn | 0.58.0 | BSD-3-Clause |
| SQLAlchemy | 2.1.10 | MIT |
| aiosqlite | 0.22.1 | MIT |
| greenlet | 3.5.6 | MIT |
| anyio | 4.16.0 | MIT |
| httpx / httpcore / h11 | 0.29.0 / 1.0.9 / 0.16.0 | BSD-3-Clause |
| pytest | 9.2.0 | MIT |
| pluggy / iniconfig / packaging / Pygments | as locked | MIT / MIT / Apache-2.0 or BSD / BSD-2-Clause |
| typing-extensions, annotated-types | as locked | PSF-2.0 / MIT |

## JavaScript (frontend + component tests)

| Package | Version | License |
|---|---|---|
| react, react-dom | 18.3.1 | MIT |
| vite, @vitejs/plugin-react | 5.4.11 / 4.3.4 | MIT |
| vitest | 2.1.8 | MIT |
| jsdom | 25.0.1 | MIT |
| @testing-library/react, @testing-library/dom | 16.1.0 / 10.4.0 | MIT |
| transitive npm packages in `package-lock.json` | locked | as declared in each package's metadata (MIT / ISC / Apache-2.0 / BSD-3-Clause) |

License texts are available from each package's distribution metadata
(`pip show <pkg>`, `node_modules/<pkg>/LICENSE`); the full transitive dependency tree and
integrity hashes are pinned in `*/frontend/package-lock.json` and `requirements.lock`.
