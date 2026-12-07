"""Login Google (OAuth) compartilhado por Gmail, Agenda etc.

Arquivos em data/google/:
  credentials.json          app OAuth (Google Cloud, tipo "Desktop")
  <api>_<conta>.json        token de cada conta, ex.: gmail_pessoal.json
Se o token não existir ou vencer, o navegador abre para você logar naquela conta.
"""
from __future__ import annotations

import threading

from .paths import DATA

GOOGLE = DATA / "google"
GOOGLE.mkdir(exist_ok=True)
CREDENTIALS = GOOGLE / "credentials.json"
ACCOUNTS = ["pessoal", "faculdade"]

_cache: dict[tuple[str, str], object] = {}
_lock = threading.Lock()


def account_name(account: str | None) -> str:
    a = (account or "pessoal").strip().lower()
    aliases = {"pessoal": "pessoal", "meu": "pessoal", "principal": "pessoal",
               "faculdade": "faculdade", "facul": "faculdade", "universidade": "faculdade",
               "estudante": "faculdade"}
    a = aliases.get(a, a)
    if a not in ACCOUNTS:
        raise ValueError(f"conta '{account}' não existe. Opções: {', '.join(ACCOUNTS)}")
    return a


def service(api: str, version: str, scopes: list[str], account: str):
    """Cliente autenticado da API do Google para a conta pedida."""
    from google.auth.exceptions import RefreshError
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build

    account = account_name(account)
    key = (api, account)
    with _lock:
        svc = _cache.get(key)
        if svc is not None:
            return svc
        token = GOOGLE / f"{api}_{account}.json"
        creds = None
        if token.exists():
            creds = Credentials.from_authorized_user_file(str(token), scopes)
        if creds and not creds.valid and creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
            except RefreshError:  # app em modo Teste: refresh vence em 7 dias
                creds = None
        if not creds or not creds.valid:
            if not CREDENTIALS.exists():
                raise RuntimeError("falta data/google/credentials.json (app OAuth do Google Cloud)")
            print(f"[google] abrindo navegador: faça login na conta '{account}' ({api})")
            flow = InstalledAppFlow.from_client_secrets_file(str(CREDENTIALS), scopes)
            creds = flow.run_local_server(port=0, open_browser=True,
                                          authorization_prompt_message="")
        token.write_text(creds.to_json())
        token.chmod(0o600)
        svc = build(api, version, credentials=creds, cache_discovery=False)
        _cache[key] = svc
        return svc
