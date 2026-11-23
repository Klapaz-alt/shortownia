import json
import os
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory

from .core import AppError, Work


MODEL = "@cf/meta/llama-3.3-70b-instruct-fp8-fast"
API = "https://api.cloudflare.com/client/v4"


@dataclass(frozen=True)
class Cloudflare:
    account: str
    token: str = field(repr=False)

    @classmethod
    def from_environment(cls) -> "Cloudflare | None":
        account = os.environ.get("CLOUDFLARE_ACCOUNT_ID", "").strip()
        token = os.environ.get("CLOUDFLARE_API_TOKEN", "").strip()
        if re.fullmatch(r"[0-9a-fA-F]{32}", account) and re.fullmatch(r"[a-zA-Z0-9_.-]{20,256}", token):
            return cls(account, token)
        return None

    def rank(self, messages: list[dict], schema: dict, work: Work) -> dict:
        curl = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "curl.exe"
        if not curl.is_file():
            raise AppError("Nie można uruchomić połączenia HTTPS z Cloudflare.")
        payload = {"messages": messages, "temperature": 0.2, "max_tokens": 480,
                   "response_format": {"type": "json_schema", "json_schema": schema}}
        config = f'header = "Authorization: Bearer {self.token}"\n'.encode("ascii")
        env = {key: value for key, value in os.environ.items() if key.upper() != "CLOUDFLARE_API_TOKEN"}
        try:
            with TemporaryDirectory(prefix="shortownia-ai-") as directory:
                (Path(directory) / "request.json").write_text(
                    json.dumps(payload, ensure_ascii=False), encoding="utf-8")
                args = [str(curl), "--disable", "--silent", "--config", "-", "--proto", "=https",
                        "--connect-timeout", "8", "--max-time", "45", "--max-filesize", "1048576",
                        "--header", "Content-Type: application/json", "--data-binary", "@request.json",
                        "--write-out", "\n%{http_code}", "--url", f"{API}/accounts/{self.account}/ai/run/{MODEL}"]
                with work.process(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, cwd=directory, env=env) as process:
                    response, _ = process.communicate(config)
                    work.check()
                    if process.returncode:
                        raise AppError("Cloudflare nie odpowiedział. Ponów próbę lub wybierz analizę lokalną.")
        except OSError as error:
            raise AppError("Nie udało się połączyć z Cloudflare. Wybierz analizę lokalną lub spróbuj ponownie.") from error
        body, _, status = response.rpartition(b"\n")
        return self.parse_result(status, body)

    @staticmethod
    def parse_result(status: bytes, body: bytes) -> dict:
        try:
            data = json.loads(body)
            errors = {item.get("code") for item in data.get("errors", [])}
            if 3036 in errors:
                raise AppError("Wykorzystano dzienny limit Workers AI. Możesz wybrać analizę lokalną.")
            if 5035 in errors:
                raise AppError("Model Cloudflare jest niedostępny na koncie Free. Możesz wybrać analizę lokalną.")
            if status in (b"401", b"403"):
                raise AppError("Cloudflare odmówił dostępu. Sprawdź konto i uprawnienia tokenu Workers AI.")
            if status == b"429":
                raise AppError("Cloudflare jest przeciążony. Ponów próbę lub wybierz analizę lokalną.")
            if status != b"200" or data.get("success") is not True:
                raise AppError("Cloudflare nie ukończył analizy. Ponów próbę lub wybierz analizę lokalną.")
            result = data["result"]["response"]
            if isinstance(result, str):
                result = json.loads(result)
            if not isinstance(result, dict) or not isinstance(result.get("clips"), list):
                raise ValueError("Invalid clips")
            return result
        except (AttributeError, KeyError, TypeError, ValueError) as error:
            raise AppError("Cloudflare zwrócił nieprawidłową odpowiedź. Transkrypcja została zapisana.") from error
