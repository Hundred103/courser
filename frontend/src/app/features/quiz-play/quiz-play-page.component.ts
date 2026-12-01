import { Component, HostListener, computed, effect, inject, signal, untracked } from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { ActivatedRoute, Router } from '@angular/router';
import { catchError, map, of, startWith, switchMap } from 'rxjs';
import { AnswerPlayDTO } from '../../core/models/answer.model';
import { normalizeQuizLimits } from '../../core/models/quiz-limits.model';
import { QuestionPlayDTO } from '../../core/models/question.model';
import { QuizPlayDTO, RankingFinishDTO } from '../../core/models/quiz.model';
import { AuthService } from '../../core/services/auth.service';
import { QuizApiService } from '../../core/services/quiz-api.service';
import { QuizScoreService } from '../../core/services/quiz-score.service';
import { serverErrorMessage } from '../../core/utils/quiz-request.util';
import { awardedQuestionScore, normalizeQuizScoring, questionMaxScore } from '../../core/utils/quiz-scoring.util';
import { LoadingWheelComponent } from '../../shared/loading-wheel/loading-wheel.component';

type QuizState =
  | { status: 'loading'; quiz: null; errorMessage: '' }
  | { status: 'ready'; quiz: QuizPlayDTO; errorMessage: '' }
  | { status: 'error'; quiz: null; errorMessage: string };

interface QuizRunOptions {
  randomQuestionOrder: boolean | null;
  studyMode: boolean | null;
  playSessionId: string | null;
}

type StudyPlacement = 'soon' | 'middle' | 'nearEnd' | 'end';

interface QuizQuestionInstance extends QuestionPlayDTO {
  readonly runId: number;
  readonly rankingQuestionIndex: number;
  readonly rankingAnswerIndexes: Record<number, number>;
}

interface QuizPlaySessionSnapshot {
  version: 1;
  quizId: number;
  playSessionId: string;
  randomQuestionOrder: boolean;
  studyMode: boolean;
  questions: Array<{
    runId: number;
    questionId: number;
    answerIds: number[];
  }>;
  selectedAnswers: Record<number, number[]>;
  submittedAnswers: Record<number, number[]>;
  checkedQuestionRunIds: number[];
  currentIndex: number;
  activeSelectedQuestionId: number | null;
  studyPlacements: Record<number, StudyPlacement>;
  lastCheckedQuestionRunId: number | null;
  nextQuestionRunId: number;
  rankingAttemptId: string | null;
  resultReady: boolean;
  resultSaveConfirmed: boolean;
  completionRequestId: string;
  rankingResult: RankingFinishDTO | null;
}

@Component({
  selector: 'app-quiz-play-page',
  standalone: true,
  imports: [LoadingWheelComponent],
  templateUrl: './quiz-play-page.component.html',
  styleUrl: './quiz-play-page.component.css',
})
export class QuizPlayPageComponent {
  private static readonly MAX_RANKING_DURATION_MS = 6 * 60 * 60 * 1000;
  private readonly quizApiService = inject(QuizApiService);
  private readonly authService = inject(AuthService);
  private readonly quizScoreService = inject(QuizScoreService);
  private readonly route = inject(ActivatedRoute);
  private readonly router = inject(Router);
  readonly isMobileDevice = /Android|iPhone|iPad|iPod/i.test(navigator.userAgent) ||
    (/Macintosh/i.test(navigator.userAgent) && navigator.maxTouchPoints > 1);

  private currentQuizId: number | null = null;
  private currentPlaySessionId: string | null = null;
  private exitDecision: ((canLeave: boolean) => void) | null = null;
  private exitDecisionPromise: Promise<boolean> | null = null;

  private readonly quizState = toSignal(
    this.route.paramMap.pipe(
      map((params) => Number(params.get('id'))),
      switchMap((quizId) => {
        if (!quizId) {
          return of({
            status: 'error',
            quiz: null,
            errorMessage: 'Niepoprawny identyfikator quizu.',
          } satisfies QuizState);
        }
        return this.quizApiService.getQuizById(quizId).pipe(
          map((quiz): QuizState => ({
            status: 'ready',
            quiz,
            errorMessage: '',
          })),
          startWith({
            status: 'loading',
            quiz: null,
            errorMessage: '',
          } satisfies QuizState),
          catchError(() =>
            of({
              status: 'error',
              quiz: null,
              errorMessage: 'Nie udało się pobrać quizu.',
            } satisfies QuizState),
          ),
        );
      }),
    ),
    {
      initialValue: {
        status: 'loading',
        quiz: null,
        errorMessage: '',
      } satisfies QuizState,
    },
  );

  private readonly runOptions = toSignal(
    this.route.queryParamMap.pipe(
      map((params): QuizRunOptions => ({
        randomQuestionOrder: this.readOptionalBoolean(params.get('randomQuestionOrder')),
        studyMode: this.readOptionalBoolean(params.get('studyMode')),
        playSessionId: params.get('playSession'),
      })),
    ),
    {
      initialValue: {
        randomQuestionOrder: null,
        studyMode: null,
        playSessionId: null,
      } satisfies QuizRunOptions,
    },
  );

  readonly selectedAnswers = signal<Record<number, number[]>>({});
  readonly submittedAnswers = signal<Record<number, number[]>>({});
  readonly checkedQuestions = signal<ReadonlySet<number>>(new Set());
  readonly questions = signal<QuizQuestionInstance[]>([]);
  readonly currentIndex = signal(0);
  readonly finishButtonLabel = signal<'Zapisz' | 'Zakończ'>('Zakończ');
  readonly resultReady = signal(false);
  readonly resultSaved = signal(false);
  readonly resultSaveConfirmed = signal(false);
  readonly resultSaveError = signal<string | null>(null);
  readonly showIncompleteConfirm = signal(false);
  readonly showExitConfirm = signal(false);
  readonly activeSelectedQuestionId = signal<number | null>(null);
  readonly studyPlacements = signal<Record<number, StudyPlacement>>({});
  readonly lastCheckedQuestionRunId = signal<number | null>(null);
  readonly rankingAttemptId = signal<string | null>(null);
  readonly rankingResult = signal<RankingFinishDTO | null>(null);
  readonly rankingError = signal<string | null>(null);
  readonly rankingSeconds = signal(0);
  private readonly playSessionActive = signal(false);
  readonly confettiPieces = Array.from({ length: 36 }, (_, index) => index);
  private rankingTimer: ReturnType<typeof setInterval> | null = null;
  private rankingDeadlineTimer: ReturnType<typeof setTimeout> | null = null;
  private rankingStartedAt = 0;
  readonly studyPlacementOptions: readonly StudyPlacement[] = ['soon', 'middle', 'nearEnd', 'end'];
  readonly showAnswerFeedback = computed(() => {
    return normalizeQuizLimits(this.quiz()?.limits).showCorrectAnswers || this.resultReady();
  });

  readonly quiz = computed(() => this.quizState().quiz);
  readonly isLoading = computed(() => this.quizState().status === 'loading');
  readonly errorMessage = computed(() => this.quizState().errorMessage);
  readonly totalQuestions = computed(() => this.questions().length);
  readonly currentQuestion = computed(() => this.questions()[this.currentIndex()] ?? null);
  readonly currentQuestionNumber = computed(() => this.currentIndex() + 1);
  readonly canGoPrevious = computed(() => this.currentIndex() > 0);
  readonly canGoNext = computed(() => this.currentIndex() < this.totalQuestions() - 1);
  readonly isLastQuestion = computed(() => this.currentIndex() === this.totalQuestions() - 1);
  readonly isStudyMode = computed(() => this.runOptions().studyMode === true);
  readonly isLoggedIn = this.authService.isLoggedIn;
  readonly canLeaveQuiz = computed(() => this.resultReady() || this.checkedQuestions().size === 0);
  readonly hasUnansweredQuestions = computed(() => {
    const checkedQuestions = this.checkedQuestions();
    return this.questions().some((question) => !checkedQuestions.has(question.runId));
  });
  readonly currentQuestionChecked = computed(() => {
    const question = this.currentQuestion();
    return !!question && this.checkedQuestions().has(question.runId);
  });
  readonly canCheckCurrentQuestion = computed(() => {
    const question = this.currentQuestion();
    return (
      !!question &&
      !this.resultReady() &&
      (this.selectedAnswers()[question.runId]?.length ?? 0) > 0 &&
      !this.currentQuestionChecked()
    );
  });
  readonly canScheduleCurrentQuestion = computed(() => {
    const question = this.currentQuestion();
    return !!question && this.isStudyMode() && !this.resultReady() && this.currentQuestionChecked() &&
      !this.isLastQuestion() && !this.studyPlacements()[question.runId];
  });
  readonly scoring = computed(() => normalizeQuizScoring(this.quiz()?.scoring));
  readonly score = computed(() => {
    const submittedAnswers = this.submittedAnswers();
    const scoring = this.scoring();

    return this.questions().reduce(
      (totalScore, question) =>
        totalScore + awardedQuestionScore(question.answers, submittedAnswers[question.runId] ?? [], scoring),
      0,
    );
  });
  readonly maxScore = computed(() =>
    this.questions().reduce((total, question) => total + questionMaxScore(question.answers, this.scoring()), 0),
  );
  /** Ranked finish: show server score only (avoids TS/Java scoring drift on the medal screen). */
  readonly awaitingServerScore = computed(
    () =>
      this.resultReady() &&
      !this.isStudyMode() &&
      this.quiz()?.rankingEnabled === true &&
      (this.quiz()?.id ?? 0) > 0 &&
      this.isLoggedIn() &&
      !!this.rankingAttemptId() &&
      !this.rankingResult() &&
      !this.rankingError(),
  );
  readonly formattedScore = computed(() => {
    const ranking = this.rankingResult();
    if (ranking) return this.formatScore(ranking.scoreScaled / 100);
    if (this.awaitingServerScore()) return '…';
    return this.formatScore(this.score());
  });
  readonly formattedMaxScore = computed(() => {
    const ranking = this.rankingResult();
    if (ranking) return this.formatScore(ranking.maxScoreScaled / 100);
    if (this.awaitingServerScore()) return '…';
    return this.formatScore(this.maxScore());
  });
  readonly scorePercent = computed(() => {
    const ranking = this.rankingResult();
    if (ranking) return this.formatPercentage(ranking.scoreScaled, ranking.maxScoreScaled);
    if (this.awaitingServerScore()) return '…';
    return this.formatPercentage(this.score(), this.maxScore());
  });

  constructor() {
    effect(() => {
      const quiz = this.quiz();

      if (!quiz) {
        this.questions.set([]);
        this.currentQuizId = null;
        this.currentPlaySessionId = null;
        this.playSessionActive.set(false);
        return;
      }

      let playSessionId = this.getOrCreatePlaySessionId();
      if (quiz.id !== this.currentQuizId || playSessionId !== this.currentPlaySessionId) {
        this.currentQuizId = quiz.id;
        this.currentPlaySessionId = playSessionId;
        const configuredRandomQuestions = normalizeQuizLimits(quiz.limits).randomQuestionOrder;
        const randomQuestions = this.runOptions().randomQuestionOrder ?? configuredRandomQuestions;
        const studyMode = this.runOptions().studyMode === true;
        const ranked = quiz.rankingEnabled && quiz.id > 0 && !studyMode && untracked(this.isLoggedIn);
        this.finishButtonLabel.set(ranked ? 'Zapisz' : 'Zakończ');
        this.playSessionActive.set(false);
        this.resetQuizProgress();

        const restored = this.restorePlaySession(quiz, playSessionId, randomQuestions, studyMode);
        if (!restored) {
          // Old attempt URL must not reuse a session the server may have finished.
          if (this.runOptions().playSessionId === playSessionId) {
            playSessionId = this.replacePlaySessionId();
            this.currentPlaySessionId = playSessionId;
          }
          this.nextQuestionRunId = 1;
          this.questions.set(this.prepareQuestions(quiz.questions, randomQuestions));
        }

        this.playSessionActive.set(true);
        if (this.resultReady() && !studyMode && quiz.rankingEnabled && this.rankingAttemptId() && !this.rankingResult()) {
          this.finishRanking(quiz.id);
        } else if (!this.resultReady() && quiz.rankingEnabled && this.authService.isLoggedIn() && !studyMode && quiz.id > 0) {
          this.startRanking(quiz.id, playSessionId);
        }
      }
    });

    effect(() => {
      const quiz = this.quiz();
      const active = this.playSessionActive();
      const sessionId = this.currentPlaySessionId;
      const options = this.runOptions();
      const resultReady = this.resultReady();

      if (!active || !quiz || !sessionId) {
        return;
      }

      // effect() reads signals → one persist per interaction batch.
      this.questions();
      this.selectedAnswers();
      this.submittedAnswers();
      this.checkedQuestions();
      this.currentIndex();
      this.activeSelectedQuestionId();
      this.studyPlacements();
      this.lastCheckedQuestionRunId();
      this.rankingAttemptId();
      this.resultSaved();
      this.resultSaveConfirmed();
      this.resultSaveError();
      this.rankingResult();
      this.savePlaySession(quiz, sessionId, options);
    });

    effect(() => {
      if (!this.resultReady() || this.resultSaved()) {
        return;
      }

      const user = this.authService.user();
      const quiz = this.quiz();

      if (!user || !quiz || quiz.id < 0) {
        return;
      }

      const totalQuestions = this.totalQuestions();

      if (totalQuestions === 0) {
        return;
      }

      const ranked = !this.isStudyMode() && quiz.rankingEnabled === true && !!this.rankingAttemptId();
      if (ranked) {
        this.finishRanking(quiz.id);
        // Prefer server score for stats; wait until finish succeeds or fails.
        this.rankingResult();
        this.rankingError();
        if (!this.rankingResult() && !this.rankingError()) {
          return;
        }
      }

      const ranking = this.rankingResult();
      const effectivenessHundredths = this.isStudyMode()
        ? null
        : ranking
          ? ranking.maxScoreScaled === 0
            ? 0
            : Math.round((ranking.scoreScaled / ranking.maxScoreScaled) * 10_000)
          : Math.round(Number(this.formatPercentage(this.score(), this.maxScore()).replace(',', '.')) * 100);

      this.resultSaved.set(true);
      this.resultSaveError.set(null);
      this.quizScoreService.completeQuiz({
        requestId: this.completionRequestId,
        quizId: quiz.id,
        checkedQuestions: this.checkedQuestions().size,
        studyMode: this.isStudyMode(),
        effectivenessHundredths,
        timeZone: Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC',
      }).subscribe({ next: () => this.resultSaveConfirmed.set(true), error: (error) => this.handleSaveError(error) });
    });
  }

  selectAnswer(question: QuizQuestionInstance, answer: AnswerPlayDTO): void {
    if (this.checkedQuestions().has(question.runId) || this.resultReady()) {
      return;
    }

    this.selectedAnswers.update((answers) => {
      const selectedAnswerIds = answers[question.runId] ?? [];
      const isSelected = selectedAnswerIds.includes(answer.id);
      const nextSelectedAnswerIds = isSelected
        ? selectedAnswerIds.filter((answerId) => answerId !== answer.id)
        : [...selectedAnswerIds, answer.id];

      return {
        ...answers,
        [question.runId]: nextSelectedAnswerIds,
      };
    });
    this.activeSelectedQuestionId.set(question.runId);
    this.showIncompleteConfirm.set(false);
    this.showExitConfirm.set(false);
  }

  @HostListener('document:keydown', ['$event'])
  handleKeyboardShortcut(event: KeyboardEvent): void {
    if (
      event.repeat || event.ctrlKey || event.altKey || event.metaKey ||
      this.isLoading() || !!this.errorMessage() || this.resultReady() ||
      this.showIncompleteConfirm() || this.showExitConfirm()
    ) {
      return;
    }

    const question = this.currentQuestion();
    const key = event.key.toLowerCase();

    if (/^[1-9]$/.test(key) && question && !this.currentQuestionChecked()) {
      const answer = question.answers[Number(key) - 1];
      if (answer) {
        event.preventDefault();
        this.selectAnswer(question, answer);
      }
      return;
    }

    if (event.key === ' ' && this.canCheckCurrentQuestion()) {
      event.preventDefault();
      this.checkCurrentQuestion();
      return;
    }

    if (key === 'a' && this.canGoPrevious()) {
      event.preventDefault();
      this.goPrevious();
      return;
    }

    if (key === 'd' && this.canGoNext()) {
      event.preventDefault();
      this.goNext();
      return;
    }

    const placement = ({ q: 'soon', w: 'middle', e: 'nearEnd', r: 'end' } as const)[key as 'q' | 'w' | 'e' | 'r'];
    if (placement && this.canScheduleCurrentQuestion()) {
      event.preventDefault();
      this.scheduleCurrentQuestion(placement);
    }
  }

  checkCurrentQuestion(): void {
    const question = this.currentQuestion();

    if (!question || !this.canCheckCurrentQuestion()) {
      return;
    }

    this.finishCurrentQuestionCheck(question);
  }

  requestSaveQuiz(): void {
    if (this.resultReady()) {
      return;
    }

    if (this.hasUnansweredQuestions()) {
      this.showIncompleteConfirm.set(true);
      return;
    }

    this.commitQuizFinish();
  }

  confirmFinishQuiz(): void {
    this.showIncompleteConfirm.set(false);
    this.commitQuizFinish();
  }

  cancelFinishQuiz(): void {
    this.showIncompleteConfirm.set(false);
  }

  requestExitQuiz(): void {
    this.goBack(false);
  }

  cancelExitQuiz(): void {
    this.showExitConfirm.set(false);
    this.resolveExitDecision(false);
  }

  confirmExitQuiz(): void {
    this.showExitConfirm.set(false);
    const quiz = this.quiz();
    if (quiz && this.currentPlaySessionId) this.clearPlaySession(quiz.id, this.currentPlaySessionId);
    this.resolveExitDecision(true);
  }

  canDeactivate(): boolean | Promise<boolean> {
    if (this.canLeaveQuiz()) {
      this.discardPlaySession();
      return true;
    }

    this.showExitConfirm.set(true);
    return this.getExitDecision();
  }

  private getExitDecision(): Promise<boolean> {
    if (!this.exitDecisionPromise) {
      this.exitDecisionPromise = new Promise<boolean>((resolve) => {
        this.exitDecision = resolve;
      });
    }

    return this.exitDecisionPromise;
  }

  private resetQuizProgress(): void {
    this.completionRequestId = this.newCompletionRequestId();
    this.selectedAnswers.set({});
    this.submittedAnswers.set({});
    this.checkedQuestions.set(new Set());
    this.currentIndex.set(0);
    this.resultReady.set(false);
    this.resultSaved.set(false);
    this.resultSaveConfirmed.set(false);
    this.resultSaveError.set(null);
    this.showIncompleteConfirm.set(false);
    this.showExitConfirm.set(false);
    this.activeSelectedQuestionId.set(null);
    this.studyPlacements.set({});
    this.lastCheckedQuestionRunId.set(null);
    this.rankingAttemptId.set(null);
    this.rankingResult.set(null);
    this.rankingError.set(null);
    this.rankingSeconds.set(0);
    this.stopRankingTimers();
  }

  private getOrCreatePlaySessionId(): string {
    const requestedId = this.runOptions().playSessionId;
    if (requestedId && this.isUuid(requestedId)) {
      return requestedId;
    }

    return this.replacePlaySessionId();
  }

  private replacePlaySessionId(): string {
    const playSessionId = crypto.randomUUID();
    void this.router.navigate([], {
      relativeTo: this.route,
      queryParams: { playSession: playSessionId },
      queryParamsHandling: 'merge',
      replaceUrl: true,
    });
    return playSessionId;
  }

  private playSessionStorageKey(quizId: number, playSessionId: string): string {
    const userId = this.authService.user()?.id ?? 'guest';
    return `courser.quiz-play.v1.${userId}.${quizId}.${playSessionId}`;
  }

  private savePlaySession(quiz: QuizPlayDTO, playSessionId: string, options: QuizRunOptions): void {
    const questions = this.questions();
    const snapshot: QuizPlaySessionSnapshot = {
      version: 1,
      quizId: quiz.id,
      playSessionId,
      randomQuestionOrder: options.randomQuestionOrder ?? normalizeQuizLimits(quiz.limits).randomQuestionOrder,
      studyMode: options.studyMode === true,
      questions: questions.map((question) => ({
        runId: question.runId,
        questionId: question.id,
        answerIds: question.answers.map((answer) => answer.id),
      })),
      selectedAnswers: this.selectedAnswers(),
      submittedAnswers: this.submittedAnswers(),
      checkedQuestionRunIds: [...this.checkedQuestions()],
      currentIndex: this.currentIndex(),
      activeSelectedQuestionId: this.activeSelectedQuestionId(),
      studyPlacements: this.studyPlacements(),
      lastCheckedQuestionRunId: this.lastCheckedQuestionRunId(),
      nextQuestionRunId: this.nextQuestionRunId,
      rankingAttemptId: this.rankingAttemptId(),
      resultReady: this.resultReady(),
      resultSaveConfirmed: this.resultSaveConfirmed(),
      completionRequestId: this.completionRequestId,
      rankingResult: this.rankingResult(),
    };

    try {
      sessionStorage.setItem(this.playSessionStorageKey(quiz.id, playSessionId), JSON.stringify(snapshot));
    } catch {
      // sessionStorage full must not block play.
    }
  }

  private restorePlaySession(
    quiz: QuizPlayDTO,
    playSessionId: string,
    randomQuestionOrder: boolean,
    studyMode: boolean,
  ): boolean {
    const raw = sessionStorage.getItem(this.playSessionStorageKey(quiz.id, playSessionId));
    if (!raw) {
      return false;
    }

    try {
      const snapshot = JSON.parse(raw) as QuizPlaySessionSnapshot;
      if (
        snapshot.version !== 1 ||
        snapshot.quizId !== quiz.id ||
        snapshot.playSessionId !== playSessionId ||
        snapshot.randomQuestionOrder !== randomQuestionOrder ||
        snapshot.studyMode !== studyMode ||
        !Array.isArray(snapshot.questions) ||
        snapshot.questions.length === 0 ||
        typeof snapshot.resultReady !== 'boolean' ||
        typeof snapshot.resultSaveConfirmed !== 'boolean' ||
        !this.isUuid(snapshot.completionRequestId)
      ) {
        throw new Error('Nieprawidłowy zapis sesji.');
      }

      const sourceQuestions = new Map(quiz.questions.map((question, index) => [question.id, { question, index }]));
      const runIds = new Set<number>();
      const restoredQuestions: QuizQuestionInstance[] = snapshot.questions.map((storedQuestion) => {
        if (!Number.isInteger(storedQuestion.runId) || storedQuestion.runId < 1 || runIds.has(storedQuestion.runId)) {
          throw new Error('Nieprawidłowy identyfikator pytania.');
        }
        runIds.add(storedQuestion.runId);

        const source = sourceQuestions.get(storedQuestion.questionId);
        if (!source || !Array.isArray(storedQuestion.answerIds) || storedQuestion.answerIds.length !== source.question.answers.length) {
          throw new Error('Pytanie nie pasuje do quizu.');
        }
        const sourceAnswers = new Map(source.question.answers.map((answer) => [answer.id, answer]));
        const restoredAnswers = storedQuestion.answerIds.map((answerId) => {
          const answer = sourceAnswers.get(answerId);
          if (!answer) throw new Error('Odpowiedź nie pasuje do pytania.');
          return answer;
        });
        if (new Set(storedQuestion.answerIds).size !== storedQuestion.answerIds.length) {
          throw new Error('Powielona odpowiedź.');
        }

        return {
          ...source.question,
          runId: storedQuestion.runId,
          answers: restoredAnswers,
          rankingQuestionIndex: source.index,
          rankingAnswerIndexes: Object.fromEntries(source.question.answers.map((answer, index) => [answer.id, index])),
        };
      });

      const validAnswerMap = (value: Record<number, number[]>): Record<number, number[]> => {
        const result: Record<number, number[]> = {};
        for (const [runIdText, answerIds] of Object.entries(value ?? {})) {
          const runId = Number(runIdText);
          const question = restoredQuestions.find((candidate) => candidate.runId === runId);
          if (!question || !Array.isArray(answerIds) || answerIds.some((answerId) => !question.answers.some((answer) => answer.id === answerId))) {
            throw new Error('Nieprawidłowe zaznaczenie odpowiedzi.');
          }
          result[runId] = [...new Set(answerIds)];
        }
        return result;
      };

      const checkedRunIds = Array.isArray(snapshot.checkedQuestionRunIds) ? snapshot.checkedQuestionRunIds : [];
      if (checkedRunIds.some((runId) => !runIds.has(runId))) throw new Error('Nieprawidłowy stan pytania.');
      if (!Number.isInteger(snapshot.currentIndex) || snapshot.currentIndex < 0 || snapshot.currentIndex >= restoredQuestions.length) {
        throw new Error('Nieprawidłowa pozycja w quizie.');
      }

      this.questions.set(restoredQuestions);
      this.selectedAnswers.set(validAnswerMap(snapshot.selectedAnswers));
      this.submittedAnswers.set(validAnswerMap(snapshot.submittedAnswers));
      this.checkedQuestions.set(new Set(checkedRunIds));
      this.currentIndex.set(snapshot.currentIndex);
      this.activeSelectedQuestionId.set(runIds.has(snapshot.activeSelectedQuestionId ?? -1) ? snapshot.activeSelectedQuestionId : null);
      this.studyPlacements.set(snapshot.studyPlacements ?? {});
      this.lastCheckedQuestionRunId.set(runIds.has(snapshot.lastCheckedQuestionRunId ?? -1) ? snapshot.lastCheckedQuestionRunId : null);
      this.nextQuestionRunId = Math.max(
        ...restoredQuestions.map((question) => question.runId + 1),
        Number.isInteger(snapshot.nextQuestionRunId) ? snapshot.nextQuestionRunId : 1,
      );
      this.rankingAttemptId.set(typeof snapshot.rankingAttemptId === 'string' ? snapshot.rankingAttemptId : null);
      this.resultReady.set(snapshot.resultReady);
      // After confirmed save, skip resend; same requestId is idempotent on backend.
      this.resultSaved.set(snapshot.resultSaveConfirmed);
      this.resultSaveConfirmed.set(snapshot.resultSaveConfirmed);
      this.completionRequestId = snapshot.completionRequestId;
      this.rankingResult.set(this.isRankingFinishResult(snapshot.rankingResult) ? snapshot.rankingResult : null);
      return true;
    } catch {
      this.clearPlaySession(quiz.id, playSessionId);
      return false;
    }
  }

  private clearPlaySession(quizId: number, playSessionId: string): void {
    sessionStorage.removeItem(this.playSessionStorageKey(quizId, playSessionId));
  }

  private discardPlaySession(): void {
    const quiz = this.quiz();
    if (quiz && this.currentPlaySessionId) this.clearPlaySession(quiz.id, this.currentPlaySessionId);
  }

  private isUuid(value: string): boolean {
    return /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(value);
  }

  private isRankingFinishResult(value: unknown): value is RankingFinishDTO {
    if (!value || typeof value !== 'object') return false;
    const result = value as Partial<RankingFinishDTO>;
    return Number.isFinite(result.scoreScaled) && Number.isFinite(result.maxScoreScaled) &&
      Number.isFinite(result.durationMs) && typeof result.outsideTopFive === 'boolean' &&
      (result.position === null || Number.isInteger(result.position)) && Array.isArray(result.leaderboard);
  }

  private newCompletionRequestId(): string {
    const bytes = crypto.getRandomValues(new Uint8Array(16));
    bytes[6] = (bytes[6] & 0x0f) | 0x40;
    bytes[8] = (bytes[8] & 0x3f) | 0x80;
    const hex = Array.from(bytes, byte => byte.toString(16).padStart(2, '0')).join('');
    return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
  }

  private nextQuestionRunId = 1;
  private completionRequestId = this.newCompletionRequestId();

  private prepareQuestions(questions: QuestionPlayDTO[], randomQuestions: boolean): QuizQuestionInstance[] {
    const questionsWithRandomAnswers = questions.map((question, rankingQuestionIndex) => ({
      ...question,
      runId: this.nextQuestionRunId++,
      answers: this.shuffle(question.answers),
      rankingQuestionIndex,
      rankingAnswerIndexes: Object.fromEntries(question.answers.map((answer, index) => [answer.id, index])),
    }));

    return randomQuestions ? this.shuffle(questionsWithRandomAnswers) : questionsWithRandomAnswers;
  }

  private shuffle<T>(items: readonly T[]): T[] {
    const shuffled = [...items];

    for (let index = shuffled.length - 1; index > 0; index -= 1) {
      const randomIndex = Math.floor(Math.random() * (index + 1));
      [shuffled[index], shuffled[randomIndex]] = [shuffled[randomIndex], shuffled[index]];
    }

    return shuffled;
  }

  private finishCurrentQuestionCheck(question: QuizQuestionInstance, allowEmpty = false): void {
    const selectedAnswerIds = this.selectedAnswers()[question.runId] ?? [];

    if ((selectedAnswerIds.length === 0 && !allowEmpty) || this.checkedQuestions().has(question.runId)) {
      return;
    }

    this.applyLocalCheck(question, selectedAnswerIds);
  }

  private applyLocalCheck(question: QuizQuestionInstance, selectedAnswerIds: number[]): void {
    this.submittedAnswers.update((answers) => ({
      ...answers,
      [question.runId]: selectedAnswerIds,
    }));

    this.checkedQuestions.update((checkedQuestions) => {
      const next = new Set(checkedQuestions);
      next.add(question.runId);
      return next;
    });

    if (this.isStudyMode()) {
      this.lastCheckedQuestionRunId.set(question.runId);
    }
  }

  private commitQuizFinish(): void {
    if (this.resultReady()) {
      return;
    }

    const question = this.currentQuestion();
    if (question && !this.checkedQuestions().has(question.runId)) {
      const selectedAnswerIds = this.selectedAnswers()[question.runId] ?? [];
      if (selectedAnswerIds.length > 0) {
        this.finishCurrentQuestionCheck(question);
      }
    }

    this.resultReady.set(true);
  }

  scheduleCurrentQuestion(placement: StudyPlacement): void {
    const question = this.currentQuestion();

    if (
      !this.canScheduleCurrentQuestion() ||
      !question
    ) {
      return;
    }

    const anchorRunId = this.lastCheckedQuestionRunId();
    const anchorIndex = this.questions().findIndex((candidate) => candidate.runId === anchorRunId);

    if (anchorIndex < 0) {
      return;
    }

    const remainingCount = this.questions().length - anchorIndex - 1;
    const insertionOffset = this.studyInsertionOffset(placement, remainingCount);
    const copy: QuizQuestionInstance = {
      ...question,
      runId: this.nextQuestionRunId++,
      answers: this.shuffle(question.answers),
    };
    const questions = this.questions();
    const insertionIndex = anchorIndex + insertionOffset + 1;
    const nextQuestions = [
      ...questions.slice(0, insertionIndex),
      copy,
      ...questions.slice(insertionIndex),
    ];

    this.questions.set(nextQuestions);
    this.currentIndex.set(nextQuestions.findIndex((candidate) => candidate.runId === question.runId));
    this.studyPlacements.update((placements) => ({
      ...placements,
      [question.runId]: placement,
    }));
  }

  studyPlacementLabel(placement: StudyPlacement): string {
    return {
      soon: 'Na początek',
      middle: 'W środek',
      nearEnd: 'Pod koniec',
      end: 'Na koniec',
    }[placement];
  }

  private studyInsertionOffset(placement: StudyPlacement, remainingCount: number): number {
    const offsets: Record<StudyPlacement, number> = {
      soon: Math.ceil(remainingCount / 4),
      middle: Math.ceil(remainingCount / 2),
      nearEnd: Math.ceil((remainingCount * 3) / 4),
      end: remainingCount,
    };

    return offsets[placement];
  }

  private startRanking(quizId: number, playSessionId: string): void {
    this.quizApiService.startRankingAttempt(quizId, playSessionId).subscribe({
      next: ({ attemptId, elapsedMs }) => {
        if (this.currentQuizId !== quizId || this.currentPlaySessionId !== playSessionId) return;
        this.rankingAttemptId.set(attemptId);
        // Completion effect may already have run without an attempt id.
        if (this.resultReady()) {
          this.finishRanking(quizId);
          return;
        }
        this.rankingStartedAt = Date.now() - elapsedMs;
        this.rankingTimer = setInterval(() => {
          const elapsedMs = Date.now() - this.rankingStartedAt;
          this.rankingSeconds.set(Math.min(Math.floor(elapsedMs / 1000), QuizPlayPageComponent.MAX_RANKING_DURATION_MS / 1000));
          if (elapsedMs >= QuizPlayPageComponent.MAX_RANKING_DURATION_MS) this.finishQuizDueToRankingTimeLimit();
        }, 250);
        this.rankingSeconds.set(Math.min(Math.floor(elapsedMs / 1000), QuizPlayPageComponent.MAX_RANKING_DURATION_MS / 1000));
        this.rankingDeadlineTimer = setTimeout(
          () => this.finishQuizDueToRankingTimeLimit(),
          Math.max(0, QuizPlayPageComponent.MAX_RANKING_DURATION_MS - elapsedMs),
        );
      },
      error: () => this.rankingError.set('Nie udało się rozpocząć podejścia rankingowego. Ten wynik nie trafi do rankingu.'),
    });
  }

  private finishRanking(quizId: number): void {
    const attemptId = this.rankingAttemptId();
    if (!attemptId || this.rankingResult()) return;
    this.stopRankingTimers();
    const answers = this.questions().map((question) => ({
      questionIndex: question.rankingQuestionIndex,
      answerIndexes: (this.submittedAnswers()[question.runId] ?? []).map((answerId) => question.rankingAnswerIndexes[answerId]).filter((index): index is number => index !== undefined),
    }));
    this.quizApiService.finishRankingAttempt(quizId, attemptId, answers).subscribe({
      next: (result) => this.rankingResult.set(result),
      error: () => this.rankingError.set('Nie udało się zapisać wyniku w rankingu.'),
    });
  }

  rankingTimeText(): string {
    const seconds = this.rankingSeconds();
    const hours = Math.floor(seconds / 3600);
    const minutes = Math.floor((seconds % 3600) / 60);
    const remainingSeconds = seconds % 60;
    return hours > 0
      ? `${hours.toString().padStart(2, '0')}:${minutes.toString().padStart(2, '0')}:${remainingSeconds.toString().padStart(2, '0')}`
      : `${minutes.toString().padStart(2, '0')}:${remainingSeconds.toString().padStart(2, '0')}`;
  }

  rankingDurationText(milliseconds: number): string {
    const safeMilliseconds = Math.max(0, milliseconds);
    const hours = Math.floor(safeMilliseconds / 3_600_000);
    const minutes = Math.floor((safeMilliseconds % 3_600_000) / 60_000);
    const seconds = ((safeMilliseconds % 60_000) / 1000).toFixed(3).replace('.', ',');
    if (hours > 0) return `${hours} godz. ${minutes} min ${seconds} s`;
    if (minutes > 0) return `${minutes} min ${seconds} s`;
    return `${seconds} s`;
  }

  rankingPercentText(scoreScaled: number, maxScoreScaled: number): string {
    return `${this.formatPercentage(scoreScaled, maxScoreScaled)}%`;
  }

  private formatPercentage(score: number, maximum: number): string {
    if (maximum === 0) return '0';
    const value = Math.round((score / maximum) * 10_000) / 100;
    return value.toFixed(2).replace(/\.?0+$/, '').replace('.', ',');
  }

  private finishQuizDueToRankingTimeLimit(): void {
    if (this.resultReady() || !this.rankingAttemptId()) return;

    const question = this.currentQuestion();
    if (question && !this.currentQuestionChecked()) {
      const selectedAnswerIds = this.selectedAnswers()[question.runId] ?? [];
      if (selectedAnswerIds.length > 0) this.finishCurrentQuestionCheck(question);
    }

    this.showIncompleteConfirm.set(false);
    this.resultReady.set(true);
  }

  private stopRankingTimers(): void {
    if (this.rankingTimer) {
      clearInterval(this.rankingTimer);
      this.rankingTimer = null;
    }
    if (this.rankingDeadlineTimer) {
      clearTimeout(this.rankingDeadlineTimer);
      this.rankingDeadlineTimer = null;
    }
  }

  retrySave(): void {
    this.resultSaveError.set(null);
    this.resultSaved.set(false);
  }

  private handleSaveError(error: unknown): void {
    const message = serverErrorMessage(error) ?? 'Nie udało się zapisać rozwiązania.';

    this.resultSaveError.set(message);
  }

  private resolveExitDecision(canLeave: boolean): void {
    this.exitDecision?.(canLeave);
    this.exitDecision = null;
    this.exitDecisionPromise = null;
  }

  goPrevious(): void {
    if (this.canGoPrevious()) {
      this.showIncompleteConfirm.set(false);
      this.showExitConfirm.set(false);
      this.clearPendingSelectionForCurrentQuestion();
      this.activeSelectedQuestionId.set(null);
      this.currentIndex.update((index) => index - 1);
    }
  }

  goNext(): void {
    if (this.canGoNext()) {
      this.goToQuestion(this.currentIndex() + 1);
    }
  }

  goToQuestion(index: number): void {
    if (index < 0 || index >= this.totalQuestions() || index === this.currentIndex()) {
      return;
    }

    this.showIncompleteConfirm.set(false);
    this.showExitConfirm.set(false);
    this.clearPendingSelectionForCurrentQuestion();
    this.activeSelectedQuestionId.set(null);
    this.currentIndex.set(index);
  }

  isSelectedAnswer(question: QuizQuestionInstance, answer: AnswerPlayDTO): boolean {
    const selectedAnswerIds = this.selectedAnswers()[question.runId] ?? [];
    const isChecked = this.checkedQuestions().has(question.runId);

    return selectedAnswerIds.includes(answer.id) && (isChecked || this.activeSelectedQuestionId() === question.runId);
  }

  isCorrectAnswerVisible(question: QuizQuestionInstance, answer: AnswerPlayDTO): boolean {
    return this.showAnswerFeedback() && answer.correct && (this.resultReady() || this.checkedQuestions().has(question.runId));
  }

  isSubmittedAnswer(question: QuizQuestionInstance, answer: AnswerPlayDTO): boolean {
    return (this.submittedAnswers()[question.runId] ?? []).includes(answer.id);
  }

  isWrongSubmittedAnswer(question: QuizQuestionInstance, answer: AnswerPlayDTO): boolean {
    return this.showAnswerFeedback() && this.isSubmittedAnswer(question, answer) && !answer.correct;
  }

  isCorrectSubmittedAnswer(question: QuizQuestionInstance, answer: AnswerPlayDTO): boolean {
    return this.showAnswerFeedback() && this.isSubmittedAnswer(question, answer) && answer.correct;
  }

  goBack(clearSession = true): void {
    if (clearSession) this.discardPlaySession();
    this.router.navigateByUrl('/');
  }

  isQuestionChecked(question: QuizQuestionInstance): boolean {
    return this.checkedQuestions().has(question.runId);
  }

  isQuestionFullyCorrect(question: QuizQuestionInstance): boolean {
    if (!this.isQuestionChecked(question)) {
      return false;
    }

    const selectedAnswerIds = this.submittedAnswers()[question.runId] ?? [];
    const correctAnswerIds = question.answers
      .filter((answer) => answer.correct)
      .map((answer) => answer.id);

    return (
      selectedAnswerIds.length === correctAnswerIds.length &&
      correctAnswerIds.every((answerId) => selectedAnswerIds.includes(answerId))
    );
  }

  questionScorePercentage(question: QuizQuestionInstance): number {
    if (!this.isQuestionChecked(question)) {
      return 0;
    }

    const selectedIds = this.submittedAnswers()[question.runId] ?? [];
    const awarded = awardedQuestionScore(question.answers, selectedIds, this.scoring());
    const maximum = questionMaxScore(question.answers, this.scoring());

    // maxScore 0: UI still shows 100% vs 0% for correct vs wrong.
    if (maximum <= 0) {
      return this.isQuestionFullyCorrect(question) ? 100 : 0;
    }

    return Math.max(0, Math.min(100, (awarded / maximum) * 100));
  }

  questionScoreText(question: QuizQuestionInstance): string {
    const selectedIds = this.submittedAnswers()[question.runId] ?? [];
    const awarded = awardedQuestionScore(question.answers, selectedIds, this.scoring());
    const maxScore = questionMaxScore(question.answers, this.scoring());
    return `${this.formatScore(awarded)}/${this.formatScore(maxScore)}`;
  }

  answerPointsLabel(question: QuizQuestionInstance, answer: AnswerPlayDTO): string | null {
    if (!this.showAnswerFeedback() || this.scoring().mode !== 'custom' || (!this.isQuestionChecked(question) && !this.resultReady())) {
      return null;
    }

    return this.formatScore(answer.points ?? 0);
  }

  questionImageSrc(question: QuestionPlayDTO): string | null {
    return question.image || null;
  }

  private clearPendingSelectionForCurrentQuestion(): void {
    const question = this.currentQuestion();

    if (!question || this.checkedQuestions().has(question.runId)) {
      return;
    }

    this.selectedAnswers.update((answers) => {
      const next = { ...answers };
      delete next[question.runId];
      return next;
    });
  }

  private formatScore(score: number): string {
    const roundedScore = Math.round(score * 100) / 100;

    if (Number.isInteger(roundedScore)) {
      return roundedScore.toString();
    }

    return roundedScore.toFixed(2).replace(/0+$/, '').replace('.', ',');
  }

  private readOptionalBoolean(value: string | null): boolean | null {
    if (value === 'true') {
      return true;
    }

    if (value === 'false') {
      return false;
    }

    return null;
  }
}
