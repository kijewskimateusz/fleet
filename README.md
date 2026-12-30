# Fleet

Fleet instaluje narzędzia i utrzymuje ich konfigurację na komputerach Mac oraz serwerach Debian i Ubuntu. Każda maszyna ma własny profil. Wspólne definicje pochodzą z gałęzi `master`. CLI uruchamia Ansible lokalnie albo na wskazanych hostach przez SSH.

## Instalacja CLI

Na Macu z Apple Silicon i Homebrew oraz na Linuksie użyj tego samego instalatora. O tym, które narzędzia trafią na maszynę, decydują profil i wybrane dodatki. Opcja `--install-only` instaluje samo CLI. Pominięcie jej uruchamia kreator wyboru profilu. Do pobrania instalatora wystarczą Bash, curl i certyfikaty CA. Synchronizacja wymaga Git.

```bash
curl -fsSL https://raw.githubusercontent.com/kijewskimateusz/fleet/fleet-cli/install.sh | bash -s -- --install-only
export PATH="$HOME/.local/bin:$PATH"
fleet --version
fleet profiles
fleet init
```

Na [workerze](#instalacja-na-samym-workerze) możesz od razu podać `--profile worker`. Przy pierwszej konfiguracji domyślny profil to `worker` na Linuksie i `workstation` na macOS.

Publiczny instalator zawiera identyfikator rewizji źródłowej i adres Git. Nie wymaga konta GitHub. Przed uruchomieniem na maszynie klienta sprawdź pochodzenie skryptu. Aby przypiąć konkretną wersję, zastąp nazwę gałęzi w adresie pełnym SHA commitu instalatora.

### Praca nad katalogiem narzędzi

Do edycji aplikacji i zestawów przyda się lokalna kopia projektu. Wymaga Git i `uv`.

```bash
git clone https://github.com/kijewskimateusz/fleet.git
cd fleet
./fleet setup
./fleet self-install
fleet repo
```

`./fleet self-install` pobiera opublikowaną rewizję i zapamiętuje ścieżkę do lokalnej kopii Git. Można też wskazać ją poleceniem `fleet repo ŚCIEŻKA`. Do testów nieopublikowanych zmian służy `./fleet self-install --local`. Taki podgląd nie stanowi źródła synchronizacji.

Instalacja zapisuje polecenie w `~/.local/bin/fleet` i osobne środowisko Pythona 3.14 oraz Ansible w `~/.local/share/fleet/releases/`. Nie modyfikuje plików startowych powłoki. Własne ścieżki można ustalić podczas instalacji przez `FLEET_HOME` i `FLEET_BIN_DIR`. Przy niestandardowym `FLEET_HOME` domyślną lokalizacją polecenia jest `$FLEET_HOME/bin/fleet`. Zainstalowany program pamięta te ścieżki. Flaga `--install-only` pomija konfigurację maszyny.

## Profil bieżącej maszyny

| Profil | Zastosowanie |
| --- | --- |
| `minimal` | Linux lub macOS, Git i jq dla bieżącego użytkownika, bez zakładania konta agenta |
| `workstation` | Mac z Homebrew, Ghostty, Zsh, tmux i narzędziami terminalowymi |
| `controller` | MacBook z aplikacją T3 Code, narzędziami sterującymi i terminalem |
| `worker` | Debian, Ubuntu lub Mac mini z oddzielnym kontem `worker`, Codex CLI, Mosh i przygotowaniem do T3 Code |

Na Macu z aktywnymi dowiązaniami najpierw sprawdź [procedurę Stow](#laptop-ze-stow). Na macOS wymagane są Apple Silicon i Homebrew. Szczególne wymagania konta `provision` dotyczą profilu `worker` na Macu mini. Na Linuksie instalację pakietów wykonuje administrator z sudo lub root.

```bash
# Przykład na Macu. Zobacz plan przed zapisaniem wyboru.
fleet init --profile workstation --name mac-01 --non-interactive --plan
fleet init --profile workstation --name mac-01 --non-interactive --no-apply
fleet profile
fleet plan
fleet apply
fleet install slack vscode
fleet doctor
```

`fleet init` bez argumentów uruchamia kreator z potwierdzeniem przed instalacją. `--no-apply` zapisuje tylko wybór w `~/.local/share/fleet/local/machine.yml`. Stary plik `local/worker.yml` jest odczytywany do pierwszego zapisu nowego formatu. `fleet apply --profile minimal` wybiera i stosuje inny profil. Zmiana profilu rozpoczyna nową listę dodatków. Nie usuwa już zainstalowanych programów. Przy ponownej inicjalizacji tego samego profilu `--with` i `--without` zastępują odpowiednie listy.

`fleet install` przyjmuje nazwy modułów z `fleet tools`, np. `fleet install tmux fzf`. Instaluje wskazane narzędzia, tworzy brakujące ustawienia i dodaje je do lokalnego wyboru po sukcesie. Tryb `--check` i nieudana instalacja pozostawiają poprzedni zapis wyboru. W razie błędu część pakietów może już być na dysku.

Na profilach `controller` i `workstation` opcja `fleet init --config-only kitty,tmux --no-apply` zapisuje listę modułów, dla których Fleet ma obsługiwać same preferencje. Działa również dla narzędzi domyślnych profilu. Ponowne użycie opcji zastępuje listę. Pusta wartość `--config-only ''` ją czyści. Późniejsze `fleet install tmux` włącza również instalację pakietu tmux.

## Pobieranie zmian

Publiczny instalator automatycznie ustawia źródło Git. Aby zmienić je dla tej maszyny, użyj polecenia `fleet source URL`. Fleet uruchamia pobrany kod i playbooki, więc używaj tylko kontrolowanego źródła. Nie umieszczaj tokenów w URL. Można też wskazać źródło na jedno uruchomienie przez `FLEET_ORIGIN`.

```bash
# Opcjonalna zmiana źródła
fleet source https://github.com/kijewskimateusz/fleet.git
fleet status
fleet sync --check
fleet sync
fleet update --check
fleet update
fleet upgrade
```

| Polecenie lokalne | Działanie |
| --- | --- |
| `fleet profile`, `fleet profiles`, `fleet plan`, `fleet tools` | Zapisany wybór, dostępne profile, plan i moduły. Plan i lista narzędzi uwzględniają roboczy `catalog.yml` z powiązanej kopii Git |
| `fleet apply`, `fleet install` | Pakiety i brakujące pliki. Pobierają definicje ze skonfigurowanego źródła Git. Bez źródła używają lokalnej instalacji i uwzględniają powiązany `catalog.yml` |
| `fleet status`, `fleet sync` | Porównanie i synchronizacja preferencji. Można zawęzić operację przez `--tool ghostty` |
| `fleet update` | Aktualizacja pakietów wybranych przez profil, w tym narzędzi z wersjami przypiętymi w rolach |
| `fleet upgrade` | Aktualizacja samego Fleet. Poprzednia wersja pozostaje aktywna do przygotowania nowej. Profil jest przechowywany niezależnie |

Jeśli używasz starszego CLI przeznaczonego tylko dla workerów, uruchom `fleet upgrade`. Po aktualizacji `fleet profiles` pokaże wszystkie cztery profile. Bieżący profil `worker`, dodatki i ustawienia maszyny pozostaną bez zmian.

`sync` i `update` domyślnie wymagają dostępu do źródła. Na maszynę klienta bez dostępu do Git przekaż plik zbudowany z opublikowanego SHA. Po ponownym uruchomieniu `bash fleet.sh --install-only` możesz użyć `fleet update --installed` oraz `fleet sync --installed`. To jawny wybór dostarczonej rewizji, bez pobierania repozytorium. Menedżery pakietów nadal mogą wymagać sieci. Podgląd roboczy nie jest źródłem synchronizacji.

## Moduły narzędzi

Wbudowane moduły mają osobne katalogi w `roles/`. Proste definicje Homebrew dodawane przez CLI i nazwane zestawy są w [catalog.yml](catalog.yml). Profil wybiera domyślne moduły. Zakres i host mogą dodać albo wyłączyć konkretne narzędzia. `./fleet tools` pokazuje lokalny katalog modułów, obsługiwane systemy oraz synchronizowane ścieżki.

```bash
./fleet tools --profile workstation
./fleet tools --profile worker
```

### Przykład z Ghostty na kilku MacBookach

[Moduł Ghostty](roles/ghostty/module.yml) instaluje aplikację przez Homebrew i tworzy brakujący `~/.config/ghostty/config` z [Twojego profilu](roles/ghostty/files/config). Edytuj właśnie ten plik w module. Wypchnij zmianę na `master` przed synchronizacją.

Zdalny Mac z Apple Silicon wymaga działającego SSH przez Tailscale, potwierdzonego klucza hosta, odpowiedniego tagu oraz konta użytkownika, który korzysta z aplikacji i zarządza Homebrew. Przygotuj wpis dla każdego Maca. W przykładzie zastąp `macuser` nazwą konta, a `ID_WEZLA` potwierdzonym identyfikatorem.

```bash
./fleet init mac-01 --profile workstation --user macuser --scope personal --group macbooks --non-interactive
./fleet pin mac-01 --scope personal --node-id ID_WEZLA
./fleet plan --scope personal --group macbooks --tool ghostty
./fleet apply --scope personal --group macbooks --tool ghostty --check
./fleet apply --scope personal --group macbooks --tool ghostty
```

Do tej samej grupy możesz dodać obecny kontroler przez `./fleet init NAZWA --scope personal --edit --group macbooks --non-interactive`, jeśli ma już wpis w inventory. Na laptopie ze Stow najpierw sprawdź [procedurę przejęcia plików](#laptop-ze-stow). Fleet zatrzyma zapis przez dowiązanie katalogu `~/.config`.

Po wypchnięciu zmiany profilu na `master` sprawdź i zastosuj ją na wybranych Macach.

```bash
./fleet status --scope personal --group macbooks --tool ghostty
./fleet sync --scope personal --group macbooks --tool ghostty --check
./fleet sync --scope personal --group macbooks --tool ghostty
```

Filtr `--tool` ogranicza `plan`, `apply`, `update`, `doctor`, `status` i `sync` do jednego skonfigurowanego modułu. Host bez tego modułu zostanie pominięty. Aby go włączyć na stałe, dodaj nazwę do `extra_roles` hosta, `scope_roles` zakresu albo użyj `init --edit --with`. Sprawdzenie tożsamości i zabezpieczenia ścieżek obowiązują również przy wyborze jednej aplikacji. Synchronizacja jednego modułu zachowuje sumy kontrolne i rewizje pozostałych.

### Katalog aplikacji i zestawów w Git

`fleet apps` i `fleet bundles` edytują [catalog.yml](catalog.yml) w kopii repozytorium wskazanej przez `fleet repo`. Po instalacji z tej kopii polecenia `fleet` i `./fleet` edytują ten sam plik. Wywołanie `./fleet` zawsze odnosi się do projektu, w którym jest skrypt. Możesz też edytować YAML ręcznie.

```bash
fleet repo                       # pokaż powiązaną kopię
fleet repo ~/fleet            # po przeniesieniu projektu lub instalacji z paczki
git -C "$(fleet repo)" status --short -- catalog.yml
```

Edytowanie definicji nie uruchamia instalacji, nie dodaje pliku do indeksu i nie wykonuje commitu ani pushu. `fleet init`, `fleet tools` i `fleet plan` widzą nowy katalog od razu. Przy skonfigurowanym `fleet source` polecenia `fleet install` i `fleet apply` pobierają wersję wypchniętą na `origin/master`. Zmianę dostępną na innych maszynach można wtedy zastosować przez `fleet apply` lub `fleet install NAZWA`. Lokalny wybór zestawów, inventory i dane logowania pozostają na maszynie.

Na maszynie bez kopii Git instalator dostarcza katalog tylko do odczytu. Do korzystania z jego aplikacji i zestawów nie potrzeba repozytorium. `fleet upgrade` odświeża tę kopię ze źródła Git. Profil `worker` pozwala wybrać tylko zestawy, których wszystkie moduły są dopuszczone na workerach. Do edycji wskaż lokalną kopię przez `fleet repo ŚCIEŻKA`. Polecenie `fleet repo --detach` odłącza ją bez usuwania plików. Powiązanie katalogu i adres zaufanego źródła wdrożeń (`fleet source`) są niezależne.

Jeśli poprzednia wersja utworzyła `~/.local/share/fleet/local/catalog.yml`, przejrzyj go i przenieś wybrane wpisy do repozytorium. Fleet pozostawia stary plik na dysku i pomija go przy odczycie.

### Dodawanie aplikacji Homebrew i tworzenie zestawów

`fleet apps` pokazuje proste definicje Homebrew. `fleet tools` obejmuje też moduły z własnymi zadaniami i konfiguracją. Dla każdej nowej aplikacji sprawdź nazwę w Homebrew, np. `brew info --cask zoom`. Przy rejestracji Fleet sprawdza składnię nazwy. Dostępność pakietu sprawdza Homebrew podczas instalacji.

```bash
# Dodaj przykładową aplikację GUI i program terminalowy
fleet apps add zoom --cask
fleet apps add rg --brew ripgrep

# Utwórz i rozbuduj zestaw
fleet bundles create office teams slack chrome
fleet bundles add office zoom
fleet bundles list
fleet bundles show office
```

Wariant `--cask` obsługuje aplikacje graficzne, a `--brew` formuły. Jeśli pominiesz nazwę pakietu po fladze, Fleet użyje podanej nazwy aplikacji. Zestaw składa się z nazw narzędzi Fleet, np. `teams` wskazuje `microsoft-teams`, a `chrome` wskazuje `google-chrome`. Nie można zagnieżdżać zestawów. Każda nazwa może oznaczać tylko jedno narzędzie lub jeden zestaw. Definicje z `apps add` są przeznaczone dla macOS poza profilem `worker`.

Tworzenie i edytowanie katalogu nie uruchamia instalacji. Na nowym Macu wybierz profil przed `install`. Jeśli masz już profil, pomiń pierwszy wiersz.

```bash
fleet init --profile workstation --no-apply --non-interactive
fleet install office --check
fleet install office
fleet plan --tool office
fleet update --tool office --check
```

Po udanym `install` w profilu pozostaje nazwa zestawu. Po dodaniu do niego aplikacji ponów `fleet install office` lub uruchom `fleet apply`. Zestawu można też użyć w `--with`, `--without`, polach YAML z listami modułów i filtrze `--tool`. Przykładowo `fleet init --profile workstation --with office --without slack --plan --non-interactive` pokaże skład profilu bez Slacka. Wyłączenia i ograniczenia profilu dotyczą wszystkich członków zestawu. `sync` przenosi jedynie zarządzane preferencje.

```bash
fleet bundles remove office zoom
fleet apps remove zoom
fleet bundles delete office
```

`remove` usuwa wpis, a `delete` cały zestaw. Aplikacje zostają na dysku. Przed usunięciem zestawu używanego w profilu usuń odniesienie z listy dodatków lub wyłączeń. Dla lokalnego profilu użyj `fleet init --no-apply`, wpisując pozostałe nazwy w polu `Add` albo `-`, żeby wyczyścić listę. Fleet blokuje usunięcie definicji używanej przez inny wpis. Komenda `fleet bundle HOST --scope ZAKRES` nadal generuje paczkę startową hosta.

Przykładowy katalog dla powyższych poleceń przed usunięciem Zooma

```yaml
apps:
  zoom: {cask: zoom}
  rg: {brew: ripgrep}
bundles:
  office: [teams, slack, chrome, zoom]
```

### Dodawanie modułu z własnymi ustawieniami

1. Utwórz `roles/NAZWA/module.yml`. Wskaż nazwę pakietu w `apt`, `brew` albo `cask`. Opcjonalne `command` lub `app` pozwala sprawdzić wynik instalacji. Dla instalacji niestandardowej ustaw `tasks: true` i dodaj `tasks/main.yml`.
2. W sekcji `preferences` przypisz ścieżce względem katalogu domowego nazwę pliku z `files/`. Dla komputerów Mac z profilem biurkowym moduł może mieć dodatkową mapę ścieżek w `desktop.yml`. Zastępuje ona wpisy o tym samym celu. Przykład zawiera [moduł Zsh](roles/zsh/desktop.yml). Profil `worker` pomija ustawienia z `desktop.yml`, również na macOS. Nowy cel synchronizacji dodaj też do listy dozwolonych ścieżek w [module Ansible](playbooks/library/fleet_preferences.py). Sekrety i stan aplikacji zostaw lokalnie.
3. Profil `worker` dopuszcza tylko moduły jawnie oznaczone `worker: true`. Nie dodawaj tego ustawienia do aplikacji graficznych. Uruchom `./tests/check.sh` oraz `./fleet installer --local`.

## Zmiany lokalne i synchronizacja

**Zmianę można rozesłać dopiero po jej wypchnięciu na `origin/master`.** Edycje, pliki w indeksie, lokalne commity i inne gałęzie pozostają poza wdrożeniem. Push udostępnia wersję. Moment synchronizacji wybierasz sam.

| Operacja na inventory lub w katalogu projektu | Źródło |
| --- | --- |
| `init`, `plan`, `local`, `installer --local`, `bundle --local` | Bieżące pliki. Podgląd i eksperymenty na jednej maszynie |
| `status`, `sync`, `apply`, `update`, `doctor`, `installer`, `bundle` | Jedna świeżo pobrana rewizja z `origin/master`, także przy `--check` |
| `pin`, `list` | Prywatne inventory na kontrolerze |

Fleet pobiera gałąź do tymczasowego repozytorium i wyświetla pełny SHA. Wszystkie hosty i zakresy w danym przebiegu korzystają z tej samej wersji skryptów, ról, playbooków i ustawień. Lokalny checkout, indeks i referencje pozostają bez zmian. Błąd pobierania lub brak kodu Fleet na zdalnym `master` przerywa operację. Przed pierwszą publikacją źródeł możesz używać trybu lokalnego. Wybór hostów, modułów i parametrów połączenia nadal pochodzi z prywatnego inventory. Fleet nie wysyła go do Git.

```bash
./fleet status --all
./fleet sync --scope lab lab-01 --check
./fleet sync --scope lab lab-01
./fleet sync --scope personal --group workers
./fleet sync --all
```

`status` sprawdza stan bez zapisu. Bez argumentów `status` i `sync` działają lokalnie. Podanie hosta i zakresu, grupy i zakresu albo `--all` wybiera operację na inventory. `status --scope lab` sprawdza samo laboratorium. Opcja `--all --scope lab` ogranicza operację do jednego zakresu. Obie komendy łączą się z hostami i sprawdzają ich tożsamość. Nie instalują ani nie aktualizują pakietów.

Własne preferencje mają [Zsh](roles/zsh/files/zshrc), [tmux](roles/tmux/files/tmux.conf), [Starship](roles/starship/files/starship.toml), [Ghostty](roles/ghostty/files/config), [Kitty](roles/kitty/module.yml) i [AeroSpace](roles/aerospace/module.yml). Poza zakresem synchronizacji są dane logowania, klucze, sesje, lokalna tożsamość Git i dodatkowe pliki użytkownika. Nie używaj surowego `ansible-playbook` do rozsyłania roboczych zmian, bo kontrolę źródła wykonuje CLI.

Po wdrożeniu w katalogu domowym właściciela ustawień powstaje `.fleet-preferences.json` z SHA rewizji i sumami plików. `apply` i instalator tworzą brakujące pliki. Stan początkowy zostaje zapisany, jeśli ustawienia odpowiadają pobranej wersji. Na starszym hoście bez zapisu stanu pierwsze `sync` może przyjąć istniejące pliki identyczne z wersją opublikowaną.

- `update available` oznacza, że plik na maszynie zgadza się z poprzednią rewizją. `sync` może go zaktualizować.
- `local changes` lub `conflict` oznacza lokalną edycję. `unmanaged` oznacza inny plik bez znanej wersji bazowej, a `missing` brak pliku. W tych przypadkach Fleet pomija zapis na tym hoście i zwraca błąd. Zachowaj lokalną wersję poza zarządzaną ścieżką, porównaj ją z repozytorium i uzgodnij treść przed kolejnym przebiegiem. Do utworzenia brakujących plików służy `apply`.
- Wycofanie zmiany dla floty wymaga opublikowania poprawki lub commitu odwracającego zmianę na `master`, a potem ponownego `sync`. Kolejny przebieg obejmie także maszyny, które były offline.

## Publikacja instalatora

Po wypchnięciu i przetestowaniu zmian na `master` administrator może opublikować instalator. Skrypt buduje paczkę z `origin/master` i zapisuje wyłącznie wygenerowany plik `install.sh` na gałęzi `fleet-cli`. Publikacja wymaga GitHub CLI i prawa zapisu do publicznego repozytorium Fleet.

```bash
./scripts/publish-installer.sh --dry-run
./scripts/publish-installer.sh
```

## Instalacja na samym workerze

### Pobieranie przez curl

Otwórz terminal na maszynie lub połącz się przez interaktywne SSH. W skryptach wdrożeniowych używaj adresu poniżej i podawaj `--profile worker` także na Macu mini. Kreator pyta o nazwę hosta i wybór narzędzi. Tailscale pozostaje opcjonalny.

```bash
curl -fsSL https://raw.githubusercontent.com/kijewskimateusz/fleet/fleet-cli/install.sh | bash -s -- --profile worker
```

Aby wyświetlić plan bez instalowania pakietów lub zapisywania profilu, użyj poniższego polecenia.

```bash
curl -fsSL https://raw.githubusercontent.com/kijewskimateusz/fleet/fleet-cli/install.sh \
  | bash -s -- vm-01 --profile worker --scope lab --with shell --non-interactive --plan
```

### Z pliku lub lokalnej kopii kodu

Aby przygotować instalator z repozytorium, uruchom `./fleet setup` (jeśli brakuje środowiska) i `./fleet installer`. Powstanie plik `~/.local/share/fleet/bundles/fleet.sh`. Plik zawiera wszystkie profile, moduły i ich deklarowane konfiguracje, bez historii Git, prywatnego inventory, plików klientów i kluczy. Po aktualizacji ról wygeneruj go ponownie. Przekaż plik zaufanym kanałem i przed uruchomieniem porównaj jego sumę SHA-256 z wynikiem `./fleet installer`.

Do testów przed pushem użyj `./fleet installer --local` lub `./fleet bundle lab-01 --scope lab --local`. Te pliki trafiają wyłącznie do `~/.local/share/fleet/previews/`. Nie są wykorzystywane przez skrypt publikacji. Testowe uruchomienie `./fleet local` z katalogu roboczego nie oznacza hosta jako zsynchronizowanego.

**Z terminala VM** uruchom `bash fleet.sh --profile worker` w katalogu, do którego skopiowano plik. Jeśli masz już zaufaną kopię kodu na maszynie, odpowiednikiem jest `./fleet local`.

**Przez istniejące SSH** użyj swojego konta administracyjnego na maszynie. Poniżej `admin@vm` oznacza dotychczasowe dane połączenia. Na macOS do sprawdzenia sumy użyj `shasum -a 256`.

```bash
scp ~/.local/share/fleet/bundles/fleet.sh admin@vm:
ssh admin@vm 'sha256sum ~/fleet.sh'
ssh -t admin@vm 'bash ~/fleet.sh --profile worker'
```

Kreator pyta o zakres, nazwę maszyny, dodatkowe role, wyłączenia i Tailscale. Po zatwierdzeniu planu Ansible działa na tym samym hoście z połączeniem `local`. Nie wymaga drugiego połączenia SSH. Domyślna odpowiedź na pytanie o Tailscale zachowuje obecną konfigurację sieci. Narzędzia są dostępne dla konta `worker`. Wejdź na nie przez `sudo -iu worker`, skonfiguruj Git i zaloguj dostawcę. Samo utworzenie konta nie nadaje mu zdalnego dostępu SSH.

**Bez pytań** można najpierw obejrzeć plan, potem go wykonać. Na kolejnym uruchomieniu z tego samego konta wystarczy ostatnie polecenie.

```bash
bash fleet.sh vm-01 --profile worker --scope client_a --with shell,databricks --non-interactive --plan
bash fleet.sh vm-01 --profile worker --scope client_a --with shell,databricks --non-interactive
fleet apply
```

- Instalator pobiera zależności z sieci, w tym Python i Ansible przez `uv`. Przy instalacji pozostawia działające CLI z własnym środowiskiem na koncie administratora. Sam podgląd używa środowiska tymczasowego. Na minimalnym Linuksie może najpierw doinstalować curl i certyfikaty. `--plan` pomija instalację pakietów systemowych, konfigurację kont i zapis wyboru.
- Linux wymaga roota albo administratora z sudo. Przy `--non-interactive` sudo musi działać bez pytań. Skrypt tworzy brakujące konto `worker`, pozostawiając konto administratora i ustawienia SSH bez zmian. Na Macu mini uruchom go jako `provision` po przygotowaniu kont, narzędzi Apple i Homebrew opisanych poniżej.
- **Tailscale jest opcjonalny**. Wybierz `y` w kreatorze lub dodaj `--tailscale`. Przy pierwszej rejestracji podaj jednorazowy klucz w ukrytym polu albo dostarcz go jako plik roota opisany poniżej. W trybie bez pytań wymagany jest plik. Zakres `client_a` oczekuje tagu `tag:client-a`. Przy pierwszym dołączeniu włączany jest Tailscale SSH. Na już podłączonym urządzeniu skrypt sprawdza istniejącą tożsamość bez zmiany trybu SSH. Zachowaj dostęp przez konsolę przy zmianach sieci.
- Po sukcesie ustawienia są w `~/.local/share/fleet/local/machine.yml` na koncie uruchamiającym instalator. Kolejne uruchomienia zachowują nazwę, zakres, wybrane moduły i ewentualne przypisanie do węzła. Przełączniki `--with` i `--without` zastępują odpowiednie listy.
- **Późniejsze zarządzanie z MacBooka** jest opcjonalne. Lokalny zakres określa tag, bez pobierania prywatnych reguł kontrolera. Aby włączyć zarządzanie, zapewnij dostęp administracyjny jako `provision`, zadeklaruj ten sam host i moduły przez `fleet init --remote` na MacBooku, zweryfikuj klucz SSH i ID węzła, wykonaj `./fleet pin` i porównaj `./fleet plan`. Przy zmianach docelowo zarządzanych centralnie stosuj inventory MacBooka. Sam instalator nie synchronizuje inventory ani nie zmienia polityki tailnetu.

## Start na kontrolerze

Potrzebujesz Git, OpenSSH i `uv` (na Macu np. `brew install uv`). W katalogu repozytorium uruchom poniższe polecenia. Pierwsze tworzy lokalne środowisko Pythona 3.14 z zależnościami przypiętymi w [pliku blokady](requirements-controller.lock). Drugie pokazuje plan bez łączenia się z hostem.

```bash
./fleet setup
.venv/bin/ansible-playbook -i inventories/example/hosts.yml playbooks/plan.yml --limit lab-01
```

`fleet init --remote` otwiera kreator inventory. Nazwa hosta jako argument pozycyjny również oznacza wpis w inventory. Żadna z tych operacji nie loguje się na zdalną maszynę. Do nazwania bieżącego komputera użyj `fleet init --name NAZWA`.

```bash
./fleet init lab-01 --profile worker --scope lab --with zsh,tmux --non-interactive
./fleet list --scope lab
./fleet plan lab-01 --scope lab
./fleet bundle lab-01 --scope lab
```

- **worker** domyślnie otrzymuje Git, jq, Mosh, Codex i katalog projektów do pracy z T3 Code przez SSH. Musi pozostać przynajmniej jeden agent, Git i T3 Code. Aplikacje GUI są niedostępne.
- **controller** działa lokalnie na macOS z Apple Silicon. Oczekuje już zainstalowanych Homebrew i aplikacji T3 Code. Zarządzanie przez SSH wymaga też działającego Tailscale z dostępnym CLI. Instaluje narzędzia terminalowe i domyślnie Ghostty. Przed pierwszym wdrożeniem na laptopie sprawdź sekcję o Stow.
- **workstation** działa na bieżącym Macu albo przez SSH na koncie zdalnym wskazanym przez `--user`. Domyślnie wybiera Git, jq, Mosh, Zsh, tmux i Ghostty. Nie wymaga kont serwerowych `provision` i `worker`.
- **Dotychczasowe skróty** nadal działają. `shell` rozwija się do `zsh,tmux,fzf,direnv,bat,zoxide`, na macOS również `starship,antidote`. `desktop` oznacza domyślnie `ghostty`. Starszy parametr `fleet_desktop_casks` może wskazywać znane paczki z katalogu. Kitty i AeroSpace wymagają osobnego wyboru. Docker CLI lub silnik na Linuksie (`docker`), Compose (`docker_compose`) i Docker Desktop (`docker_desktop`) są odrębne. Wybierz jedną dystrybucję Dockera.
- **Zakres** (np. `personal`, `lab`, `client_a`) ma własny plik `hosts.yml`, `group_vars/scope_<zakres>.yml` oraz `host_vars/<host>.yml` w `~/.local/share/fleet/inventories/<zakres>/`. Zmienna `FLEET_HOME` zmienia katalog nadrzędny `~/.local/share/fleet`. Katalog prywatny ma tryb `0700` i musi być poza repozytorium. Używaj wyłącznie zaufanego inventory.
- **Dostosowanie** działa przez `./fleet init lab-01 --scope lab --edit` albo edycję YAML. Ustaw `scope_roles`, opcjonalne `allowed_roles` (pełna lista dozwolonych ról z bazą) oraz dla hosta `extra_roles` i `disabled_roles`. Wyłączenie pozostawia już zainstalowane narzędzia. `--with` i `--without` zastępują odpowiednie listy hosta. Przykład zamiany agenta to `--with shell,claude --without codex`.

## Pierwsze uruchomienie workera

1. Uzgodnij sieć i uprawnienia. [Przykładowy fragment polityki](examples/tailscale-policy.json) wymaga dopasowania operatora, adresu kontrolera i tagów. Sprawdź go w edytorze [polityki Tailscale](https://tailscale.com/docs/reference/syntax/policy-file). Uwzględnij istniejące szerokie zezwolenia. Nie zastępuj polityki całej organizacji tym plikiem. Ogranicz dostęp do konta administracyjnego i wyklucz publiczny SSH oraz UDP dla Mosh na pozostałych interfejsach.
2. Przekaż paczkę z katalogu `bundles/<zakres>/` zaufanym kanałem. Porównaj SHA-256 wypisane przez `bundle` z sumą pobranego pliku. Rozpakuj jako root do nowego prywatnego katalogu `/opt/fleet-bootstrap`. Zachowaj dostęp przez konsolę. Paczka zawiera nazwę, oczekiwany tag i skrypty, bez inventory i kluczy.
3. Przed pierwszym uruchomieniem wstrzyknij [jednorazowy klucz](https://tailscale.com/docs/features/access-control/auth-keys) z właściwym tagiem do `/var/run/fleet/tailscale.key`. Katalog roota `0700`, plik `0600`. Domyślny tag dla `client_a` to `tag:client-a`. Użyj magazynu sekretów maszyny. Po próbie dołączenia skrypt usuwa wykorzystany plik. Przy błędach przed rejestracją usuń niewykorzystane dane z kanału dostarczającego i sprawdź stan węzła.
4. **Linux** obsługuje obrazy z systemd na amd64/arm64. Preferuj konto `provision` z prawem sudo przygotowane przez obraz. Jeśli go nie ma i brak systemowego sshd, skrypt może je utworzyć z hasłem sudo dostarczonym w osobnym pliku `/var/run/fleet/provision-password` (root, `0600`, jeden wiersz). Skrypt tworzy konto `worker` bez sudo. Uruchom jako root `bash /opt/fleet-bootstrap/linux.sh` albo użyj [cloud-init](bootstrap/cloud-init.example.yml). Po stronie kontrolera ten sam sekret sudo można przekazać przez `--become-password-file` ze wskazaniem chronionego pliku lub `--ask-become-pass`.
5. **Mac mini** wymaga wcześniej aktywowanego systemu, kont `provision` i `worker`, narzędzi Apple oraz Homebrew w `/opt/homebrew` należącego do `provision`. Uruchom jako root `bash /opt/fleet-bootstrap/macos.sh`. Obsługiwany jest [serwer w wariancie CLI](https://github.com/tailscale/tailscale/wiki/Tailscaled-on-macOS). Skrypt przerwie pracę przy wykryciu aplikacji GUI Tailscale. Sprawdź dostęp po zimnym starcie z FileVault.
6. Porównaj ID wypisane przez bootstrap i nazwę MagicDNS w panelu administracyjnym. Potwierdź klucz hosta przez zaufany kanał przed dodaniem go do `known_hosts`. SSH w Ansible wymusza sprawdzanie kluczy i wyłącza przekazywanie agenta. Zapisz potwierdzone ID poleceniem `./fleet pin lab-01 --scope lab --node-id ID_WEZLA`. Przy wymianie VM przejrzyj i zmień stare przypisanie ręcznie po weryfikacji. Nie wyłączaj sprawdzania klucza.

## Wdrożenie i praca

```bash
./fleet apply lab-01 --scope lab --check
./fleet apply lab-01 --scope lab
./fleet doctor lab-01 --scope lab
ssh worker@lab-01
mosh -p 60000:60009 worker@lab-01
```

Przy sudo wymagającym hasła dodaj wybraną opcję do każdego wywołania Ansible. `--check` pomija pobieranie artefaktów i sprawdzenie zainstalowanych programów. `doctor` wymaga dostępu administracyjnego do sprawdzenia konta workera. Sprawdza ścieżkę narzędzi i oddzielnie raportuje brak autoryzacji Codexa.

Zaloguj dostawcę i ustaw dane Git na koncie `worker`. W aplikacji T3 Code wybierz **Settings → Environments → Add environment → SSH** i podaj `worker@lab-01`. [T3 Code zarządza uruchomieniem środowiska oraz tunelem](https://t3.codes/docs/remote-access). Zweryfikuj nazwę hosta i wynik zadania w testowym projekcie przed wyłączeniem lokalnego środowiska.

`./fleet update --scope lab --group workers` aktualizuje zarządzane pakiety systemowe po jednym hoście, zatrzymując się po błędzie. Najpierw użyj `--check`. Wersje narzędzi Linux i sumy SHA-256 zmieniaj razem w rolach. Devbox wymaga osobnego sprawdzenia dostępności Nix. Rola Docker nie daje agentowi dostępu do gniazda administratora.

## Laptop ze Stow

Opcjonalne narzędzie do migracji odczytuje poprzedni układ Stow z `~/dotfiles`. Użyj `--repo ŚCIEŻKA`, jeśli poprzednia kopia znajduje się w innym miejscu. Polecenia uruchamiaj z kopii Fleet.

```bash
.venv/bin/python scripts/stow_migrate.py plan
.venv/bin/python scripts/stow_migrate.py rehearse
```

Próba odwzorowuje dowiązania w katalogu tymczasowym. Przed przełączeniem wykonaj pełną prywatną kopię źródeł i dowiązań, sprawdź odtwarzanie i zatrzymaj zapisy do konfiguracji. Przenieś dane uwierzytelniające Databricks poza Git. Przejrzyj różnice między modułami a aktywnymi plikami. Dane logowania, tożsamość Git, aliasy SSH i stan aplikacji zachowaj prywatnie.

Przykład przejęcia na Macu z systemowym Git i zachowanymi ustawieniami tmux, Kitty oraz AeroSpace. Dostosuj wybór do zainstalowanych aplikacji.

```bash
.venv/bin/python scripts/stow_migrate.py detach
./fleet self-install --local
fleet init --profile controller --with gh,streamlit --without mosh \
  --config-only git,tmux,kitty,aerospace --no-apply --non-interactive
fleet status
fleet adopt --check
fleet adopt
fleet status
```

`detach` zamienia rozpoznane dowiązania na sprawdzone kopie ich celów i zachowuje oryginalne dowiązania. `fleet adopt` sprawdza cały profil. Jeśli którykolwiek plik ma inną zawartość, brakuje go lub jest dowiązaniem, przejęcie zatrzyma się przed zapisem. Rozstrzygnij różnice ręcznie. Po zmianie modułów w repozytorium odśwież lokalną wersję przez `./fleet self-install --local`. Polecenie `fleet adopt` zapisuje tylko sumy kontrolne w `~/.fleet-preferences.json`. Nie instaluje pakietów. Lokalna wersja nie otrzymuje identyfikatora opublikowanej rewizji. Późniejsze `fleet sync` nadal wymaga opublikowanego źródła.

**Powrót do Stow.** Zachowaj oryginalne źródła, prywatną kopię oraz dziennik w `~/.fleet-stow-backup`. Wstrzymaj zapisy aplikacji, zarchiwizuj aktualny profil i plik sum kontrolnych poza Git, a następnie użyj `.venv/bin/python scripts/stow_migrate.py restore` z katalogu Fleet. Skrypt sprawdza źródła i przenosi pliki używane po migracji do `~/.fleet-stow-backup/detached`. Przed ponownym użyciem aplikacji porównaj nowsze dane prywatne z przywróconymi. Nie uruchamiaj synchronizacji przez przywrócone dowiązania.

## Testy

- `./tests/check.sh` sprawdza kreator, reguły profili, migrację, składnię i lint.
- `./tests/lab/offline.sh` testuje rejestrację z atrapą Tailscale w kontenerze bez sieci.
- `./tests/lab/local.sh` buduje instalator z lokalnego repozytorium testowego, kopiuje go przez SCP, sprawdza podgląd i przeprowadza kreator profilu `worker` po SSH i sprawdza działanie polecenia `fleet` po usunięciu instalatora.
- `./tests/lab/installed.sh` sprawdza instalację samego CLI, profil `minimal`, trwałą instalację dodatkowych narzędzi, synchronizację, aktualizacje i awarię połączenia z lokalnym serwerem Git.
- `./tests/lab/run.sh debian` i `./tests/lab/run.sh ubuntu` używają lokalnego Dockera, sieci do pobrania pakietów, SSH na loopback i tymczasowych kluczy. Sprawdzają SFTP, Mosh, CLI, restart, idempotencję, naprawę pliku oraz blokadę nieznanego dowiązania. Zmiany do synchronizacji są wypychane tylko do tymczasowego repozytorium na tym samym dysku.
