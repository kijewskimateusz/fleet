---
name: fleet
description: Obsługa Fleet CLI (fleet i ./fleet). Użyj przy instalacji Fleet, konfiguracji profili maszyn, instalowaniu narzędzi, edycji aplikacji i zestawów, synchronizacji preferencji oraz wdrażaniu i diagnozowaniu hostów z inventory Fleet.
---

# Fleet CLI

## Wybierz cel i źródło

1. Przy prośbie o instrukcję lub plan zakończ na podglądzie. Wszystkie worktree domyślnie współdzielą profil i prywatne inventory. Tymczasowy `FLEET_HOME` poza repozytorium izoluje te dane podczas prób. Instalacja pakietów nadal zmienia system.
2. Do obsługi zainstalowanego CLI użyj `fleet`. Do pracy na kodzie z bieżącego worktree uruchamiaj `./fleet` z jego katalogu głównego. Gdy brakuje środowiska Ansible, przygotuje je `./fleet setup`. Jeśli celem jest instalacja samego CLI, skorzystaj z „Instalacja CLI” w `README.md` i opcji instalatora `--install-only`. Wersję i składnię sprawdzaj przez `--version` i `POLECENIE --help`.
3. `plan` uwzględnia roboczy katalog i działa bez połączenia z hostami. Na hostach z inventory polecenia `apply`, `status`, `sync`, `update` i `doctor` korzystają z opublikowanego `origin/master`, również z `--check`. Przy rozbieżności z planem porównaj SHA wypisane przez Fleet z wersją zawierającą oczekiwaną zmianę.

## Bieżąca maszyna

- Odczytaj `fleet profile`. Jeśli profil istnieje, sprawdź `fleet plan`. Przy pierwszej konfiguracji dobierz profil przez `fleet profiles`. Przykładowy podgląd bez zapisu to `fleet init --name dev-01 --profile minimal --non-interactive --plan`. Flaga `--no-apply` **zapisuje** wybór.
- Zmiana profilu resetuje dodatki. Przy ponownym `init` opcje `--with`, `--without` i `--config-only` zastępują odpowiednie listy. Gdy użytkownik chce zarządzać samymi ustawieniami na Macu, sprawdź `--config-only` dla profili `controller` i `workstation`.
- Aby dodać narzędzie do istniejącego profilu, sprawdź nazwę w `fleet tools --profile PROFIL` lub `fleet bundles list`. Użyj `fleet install NAZWA --check`, a przy zleceniu instalacji wykonaj `fleet install NAZWA`. Potwierdź zapis w `fleet profile`. Po błędzie sprawdź też faktyczny stan pakietów przez `fleet doctor`.
- `apply` realizuje profil i tworzy brakujące pliki. `update` aktualizuje pakiety, `upgrade` wymienia samo CLI. Dla instalacji bez dostępu do Git sprawdź warunki `--installed` w sekcji „Pobieranie zmian” w `README.md`.

## Hosty i grupy

- `init --name HOST` nazywa bieżącą maszynę. `./fleet init HOST --scope ZAKRES` zapisuje wpis w inventory po potwierdzeniu lub automatycznie z `--non-interactive`. Przy pierwszym wdrożeniu przejdź przez „Start na kontrolerze” i „Pierwsze uruchomienie workera” w `README.md`. Do `pin` użyj niezależnie potwierdzonego ID węzła Tailscale i zweryfikuj klucz SSH hosta.
- Ustal cele przez `./fleet list --scope ZAKRES` i `./fleet plan HOST --scope ZAKRES`. Dla grupy zastąp `HOST` przez `--group GRUPA`. Zachowaj te same selektory przy sprawdzaniu, wykonaniu i weryfikacji. Samo `status --scope ZAKRES` obejmuje wszystkie hosty zakresu.
- Dla pojedynczego modułu dołącz `--tool NAZWA`, np. `./fleet plan lab-01 --scope lab --tool tmux`. Sprawdź `fleet.roles` i `fleet.skip` w wyniku dla każdego hosta. Przy `skip: true` filtr pominął host, nawet jeśli Ansible zwrócił `failed=0`. Do włączenia modułu służy `init HOST --scope ZAKRES --edit` z zachowaniem wcześniejszych dodatków.
- Przed wdrożeniem sprawdź `apply` lub `update` z `--check`. Ten krok może połączyć się z maszyną. Po wykonaniu zmiany sprawdź `doctor` dla tych samych celów. W wyniku odróżnij hosty zmienione, pominięte i niedostępne.

## Preferencje

Zacznij od `status` dla wybranego celu i modułu. Na bieżącej maszynie `./fleet status` porównuje pliki z kopią roboczą, a `fleet status` ze skonfigurowanym źródłem Git sprawdza wersję opublikowaną. Przed synchronizacją sprawdź, z którą wersją porównujesz pliki. Przy dowiązaniach Stow sięgnij do „Laptop ze Stow” w `README.md`.

- `update available` — sprawdź `sync --check`. Po zleconym `sync` potwierdź `current` przez `status`.
- `missing` — plik tworzy `apply`, które może też zainstalować pakiety. Przy zleceniu samej synchronizacji zgłoś brak pliku.
- `local changes`, `conflict` lub `unmanaged` — zachowaj lokalną treść i uzgodnij różnice przed ponownym zapisem.

## Aplikacje i zestawy

Do edycji `catalog.yml` w tym worktree użyj `./fleet apps add NAZWA --cask` lub `--brew` dla formuły. Zestaw twórz z nazw narzędzi Fleet przez `./fleet bundles create ZESTAW NARZĘDZIE ...`. Sprawdź `./fleet bundles show ZESTAW` i `git diff -- catalog.yml`. Polecenie `bundle HOST --scope ZAKRES` tworzy paczkę startową workera.

Zainstalowane CLI edytuje kopię wskazaną przez `fleet repo`. Edycja katalogu kończy się zmianą pliku. Przy skonfigurowanym źródle Git `fleet install` i `fleet apply` pobierają opublikowane definicje, nawet gdy `fleet plan` widzi już nowy wpis. Przy dodawaniu własnych preferencji sięgnij do „Dodawanie modułu z własnymi ustawieniami” w `README.md`.
