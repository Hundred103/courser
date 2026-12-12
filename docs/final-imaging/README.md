# Final imaging

Wygenerowane diagramy architektury Courser (PNG).

## Wymagania

Graphviz CLI (`dot`) w `PATH`:

```bash
brew install graphviz          # macOS
sudo apt install graphviz      # Ubuntu/Debian
```

Pillow (ikony w diagramie architektury, generowane do `icons/`):

```bash
pip install pillow
```

## Generowanie

```bash
cd docs/final-imaging
python3 generate.py
# opcjonalnie: zachowaj źródła Graphviz
python3 generate.py --keep-dot
```

`generate.py` ma też opcję `--suffix`, gdy chcesz zapisać kopię pod inną nazwą zamiast nadpisać pliki w `out/` (np. `python3 generate.py --suffix _backup`).

Katalog wyjściowy: `out/`

| Plik | Zawartość |
|------|-----------|
| `01_system_architecture.png` | Kontenery / serwisy — baza u góry, dane w dół (pełny przegląd) |
| `02_database_schema.png` | Pełny schemat ER `courserdb` |
| `02a_database_schema_content.png` | ERD: konta, treść quizu, statystyki (podział czytelności) |
| `02b_database_schema_ranking.png` | ERD: wersje rankingu, kody, podejścia |
| `02_database_schema_16x9.png` | Pełny schemat w układzie poziomym 16:9 |
| `03_quiz_ranking_lifecycle.png` | Operacje QuizService: kopia quizu / nowa wersja rankingu |
| `04_user_usecases.png` | Przypadki użycia UML |
| `05_class_diagram.png` | Pełny diagram klas |
| `05a_class_diagram_quiz.png` | Klasy quiz-service |
| `05b_class_diagram_user.png` | Klasy user-service |
| `06_frontend_architecture.png` | Architektura frontendu Angular |

Teksty opisowe są po polsku. Identyfikatory z kodu (tabele, endpointy, flagi, nazwy klas) pozostają po angielsku.

**Model własności:** odbiorca kodu dostaje **kopię** quizu i staje się jej `owner_user_id`. Ranking jest wspólny (`ranking_version`) tylko dopóki kopia nie zostanie edytowana rankingowo. Nie ma osobnej roli „gracz ≠ właściciel” — rozwiązywanie idzie zawsze przez własny wiersz `quizzes`.

**Uwaga schema:** obrazy pytań to `image_key` + wolumen mediów (bez `BYTEA`). Tabela `users` nie ma kolumny `role` (usunięta w Liquibase 018).
