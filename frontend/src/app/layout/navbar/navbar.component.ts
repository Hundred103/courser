import { Component, ElementRef, HostListener, inject, input, output, signal, viewChild } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Router, RouterLink } from '@angular/router';
import { AuthService } from '../../core/services/auth.service';
import { ACCENT_OPTIONS, AccentColor, DEFAULT_ACCENT_COLOR } from '../../core/models/theme.model';
import type { QuizCreatePageComponent } from '../../features/quiz-create/quiz-create-page.component';
import type { QuizPlayPageComponent } from '../../features/quiz-play/quiz-play-page.component';

@Component({
  selector: 'app-navbar',
  standalone: true,
  imports: [FormsModule, RouterLink],
  templateUrl: './navbar.component.html',
  styleUrl: './navbar.component.css',
})
export class NavbarComponent {
  private readonly authService = inject(AuthService);
  private readonly router = inject(Router);

  readonly user = this.authService.user;
  readonly isLoggedIn = this.authService.isLoggedIn;
  readonly isHome = input(false);
  readonly quizDrawerOpen = input(false);
  readonly editor = input<QuizCreatePageComponent | null>(null);
  readonly quizPlay = input<QuizPlayPageComponent | null>(null);
  readonly createQuiz = output<void>();
  readonly openQuizDrawer = output<void>();
  readonly returnHome = output<void>();
  readonly accountOpen = signal(false);
  private readonly accountTrigger = viewChild<ElementRef<HTMLButtonElement>>('accountTrigger');
  readonly accentOptions = ACCENT_OPTIONS;
  readonly settingsOpen = signal(false);
  readonly accentListOpen = signal(false);
  readonly settingsSaving = signal(false);
  readonly settingsError = signal<string | null>(null);
  settingsUsername = '';
  settingsAccent: AccentColor = DEFAULT_ACCENT_COLOR;

  onSettingsClick(): void {
    this.accountOpen.set(false);
    const user = this.user();
    if (!user) return;

    this.settingsUsername = user.username;
    this.settingsAccent = user.accentColor;
    this.settingsError.set(null);
    this.accentListOpen.set(false);
    this.settingsOpen.set(true);
  }

  cancelSettings(): void {
    if (this.settingsSaving()) return;
    this.settingsOpen.set(false);
  }

  selectAccent(accent: AccentColor): void {
    this.settingsAccent = accent;
    this.accentListOpen.set(false);
  }

  selectedAccent() {
    return this.accentOptions.find((option) => option.id === this.settingsAccent) ?? this.accentOptions[0];
  }

  saveSettings(): void {
    if (this.settingsSaving()) return;

    const username = this.settingsUsername.trim();
    if (!username) {
      this.settingsError.set('Podaj nazwę użytkownika.');
      return;
    }
    if (/\s/.test(username) || !/^[A-Za-z0-9]+$/.test(username)) {
      this.settingsError.set('Nazwa użytkownika może zawierać tylko litery A–Z i cyfry 0–9.');
      return;
    }

    this.settingsSaving.set(true);
    this.settingsError.set(null);
    this.authService.updateSettings(username, this.settingsAccent).subscribe({
      next: () => {
        this.settingsSaving.set(false);
        this.settingsOpen.set(false);
      },
      error: (error: { error?: { error?: string } }) => {
        this.settingsSaving.set(false);
        this.settingsError.set(error.error?.error ?? 'Nie udało się zapisać ustawień.');
      },
    });
  }

  @HostListener('document:keydown.enter', ['$event'])
  onEnter(event: KeyboardEvent): void {
    if (!this.settingsOpen() || this.settingsSaving()) return;
    event.preventDefault();
    this.saveSettings();
  }

  @HostListener('document:click', ['$event'])
  onDocumentClick(event: MouseEvent): void {
    const target = event.target as Element | null;
    if (this.accentListOpen() && !target?.closest('.accent-picker-area')) {
      this.accentListOpen.set(false);
    }
    if (this.accountOpen() && !target?.closest('.desktop-account')) {
      this.accountOpen.set(false);
    }
  }

  @HostListener('document:keydown.escape')
  closeAccountMenu(): void {
    if (this.accountOpen()) {
      this.accountOpen.set(false);
      this.accountTrigger()?.nativeElement.focus();
    }
  }

  logout(): void {
    this.accountOpen.set(false);
    // Same-URL navigation resolves false; log out immediately when already home.
    if (this.isHomeUrl(this.router.url)) {
      this.authService.logout();
      return;
    }
    // Navigate away first so play/editor leave guards can still keep the session.
    void this.router.navigate(['/']).then((navigated) => {
      if (navigated !== false) this.authService.logout();
    });
  }

  private isHomeUrl(url: string): boolean {
    const path = url.split('?')[0].split('#')[0];
    return path === '/' || path === '';
  }
}
