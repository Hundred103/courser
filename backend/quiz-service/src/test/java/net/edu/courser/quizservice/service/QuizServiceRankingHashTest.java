package net.edu.courser.quizservice.service;

import tools.jackson.databind.ObjectMapper;
import tools.jackson.databind.json.JsonMapper;
import net.edu.courser.quizservice.dto.AnswerCreateDTO;
import net.edu.courser.quizservice.dto.MapperDTO;
import net.edu.courser.quizservice.dto.QuestionCreateDTO;
import net.edu.courser.quizservice.dto.QuizArchiveImportDTO;
import net.edu.courser.quizservice.dto.QuizCreateDTO;
import net.edu.courser.quizservice.dto.QuizEditTitleDTO;
import net.edu.courser.quizservice.entity.Quiz;
import net.edu.courser.quizservice.entity.QuizRankingVersion;
import net.edu.courser.quizservice.entity.QuizShareCode;
import net.edu.courser.quizservice.repository.*;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.nio.file.Path;
import java.util.Base64;
import java.util.List;
import java.util.Optional;
import java.util.UUID;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

class QuizServiceRankingHashTest {
    private static final long OWNER = 7L;
    private static final String INLINE_IMAGE =
            "data:image/png;base64," + Base64.getEncoder().encodeToString(MediaStorageServiceTest.png(1));

    @TempDir
    Path storage;

    private QuizRepository quizRepository;
    private QuestionRepository questionRepository;
    private QuizShareCodeRepository shareCodeRepository;
    private QuizRankingVersionRepository rankingVersionRepository;
    private MediaStorageService mediaStorageService;
    private QuizService quizService;

    @BeforeEach
    void setUp() {
        quizRepository = mock(QuizRepository.class);
        questionRepository = mock(QuestionRepository.class);
        shareCodeRepository = mock(QuizShareCodeRepository.class);
        rankingVersionRepository = mock(QuizRankingVersionRepository.class);
        mediaStorageService = new MediaStorageService(storage.toString(), "/media");
        when(quizRepository.save(any(Quiz.class))).thenAnswer(invocation -> invocation.getArgument(0));
        when(rankingVersionRepository.save(any(QuizRankingVersion.class))).thenAnswer(invocation -> {
            QuizRankingVersion version = invocation.getArgument(0);
            version.setId(UUID.randomUUID());
            return version;
        });
        ObjectMapper objectMapper = JsonMapper.builder().build();
        quizService = new QuizService(
                quizRepository,
                questionRepository,
                shareCodeRepository,
                new MapperDTO(mediaStorageService),
                mediaStorageService,
                new QuizExportService(objectMapper, mediaStorageService, new MapperDTO(mediaStorageService)),
                rankingVersionRepository,
                mock(QuizRankingAttemptRepository.class),
                mock(QuizRankingEntryRepository.class),
                mock(RankingUserRepository.class),
                objectMapper
        );
    }

    @Test
    void savingAgainAfterAddingAnImageKeepsTheSharedRanking() {
        Quiz quiz = quizService.create(quiz("Quiz", null), OWNER);
        when(quizRepository.findByIdAndOwnerUserId(1L, OWNER)).thenReturn(Optional.of(quiz));

        quizService.update(1L, OWNER, quiz("Quiz", INLINE_IMAGE));
        QuizRankingVersion versionWithImage = quiz.getRankingVersion();
        versionWithImage.setHasLoggedImport(true);
        String storedImage = mediaStorageService.publicUrl(quiz.getQuestions().getFirst().getImageKey());

        quizService.update(1L, OWNER, quiz("Renamed quiz", storedImage));

        assertThat(quiz.getRankingVersion()).isSameAs(versionWithImage);
    }

    @Test
    void zipWithImagesRejoinsItsRankingVersion() {
        Quiz original = quizService.create(quiz("Quiz", INLINE_IMAGE), OWNER);
        QuizRankingVersion version = original.getRankingVersion();
        when(rankingVersionRepository.findById(version.getId())).thenReturn(Optional.of(version));
        when(quizRepository.existsByRankingVersion_IdAndOwnerUserIdNot(version.getId(), 8L)).thenReturn(true);
        when(quizRepository.findTitlesByOwnerUserId(8L)).thenReturn(List.of("Quiz (2024)", "Quiz (2024) (2)"));

        Quiz imported = quizService.importArchive(
                new QuizArchiveImportDTO(quiz("Quiz (2024)", INLINE_IMAGE), version.getId().toString(), false), 8L);

        assertThat(imported.getRankingVersion()).isSameAs(version);
        assertThat(imported.getTitle()).isEqualTo("Quiz (2024) (1)");
        assertThat(version.isHasLoggedImport()).isTrue();
    }

    @Test
    void shareCodeKeepsTheTitleAtGenerationAndTheOriginalRanking() {
        Quiz original = quizService.create(quiz("Geografia (kopia)", null), OWNER);
        when(quizRepository.findByIdAndOwnerUserId(1L, OWNER)).thenReturn(Optional.of(original));
        when(quizRepository.findWholeQuizByIdAndOwnerUserId(1L, OWNER)).thenReturn(Optional.of(original));
        when(shareCodeRepository.save(any(QuizShareCode.class))).thenAnswer(invocation -> invocation.getArgument(0));
        when(quizRepository.findTitlesByOwnerUserId(8L)).thenReturn(List.of("Geografia"));

        quizService.updateTitle(1L, OWNER, new QuizEditTitleDTO("Geografia"));
        QuizShareCode code = quizService.createShareCode(1L, OWNER, null);
        when(shareCodeRepository.findByCode(code.getCode())).thenReturn(Optional.of(code));
        quizService.updateTitle(1L, OWNER, new QuizEditTitleDTO("Geografia – poprawki"));

        Quiz imported = quizService.importByShareCode(code.getCode(), 8L);

        assertThat(quizService.previewByShareCode(code.getCode()).quiz().title()).isEqualTo("Geografia");
        assertThat(imported.getTitle()).isEqualTo("Geografia (1)");
        assertThat(imported.getRankingVersion()).isSameAs(original.getRankingVersion());
    }

    @Test
    void changedZipUsesASeparateRankingAndOrdinaryImportTitles() {
        Quiz original = quizService.create(quiz("Geografia", INLINE_IMAGE), OWNER);
        QuizRankingVersion version = original.getRankingVersion();
        when(rankingVersionRepository.findById(version.getId())).thenReturn(Optional.of(version));
        var archive = new QuizArchiveImportDTO(quiz("Geografia", null), version.getId().toString(), false);

        Quiz first = quizService.importArchive(archive, 8L);
        when(quizRepository.findTitlesByOwnerUserId(8L)).thenReturn(List.of("Geografia"));
        Quiz second = quizService.importArchive(archive, 8L);

        assertThat(first.getTitle()).isEqualTo("Geografia");
        assertThat(second.getTitle()).isEqualTo("Geografia (1)");
        assertThat(first.getRankingVersion()).isNotSameAs(version);
        assertThat(second.getRankingVersion()).isNotSameAs(version);
    }

    @Test
    void guestMigrationCanRetryAfterAnImportTitleCollision() {
        var archive = new QuizArchiveImportDTO(quiz("Geografia", null), null, true);
        when(quizRepository.findTitlesByOwnerUserId(OWNER)).thenReturn(List.of("Geografia"));
        Quiz imported = quizService.importArchive(archive, OWNER);
        imported.setId(1L);
        when(quizRepository.findByOwnerUserIdOrderByIdAsc(OWNER)).thenReturn(List.of(imported));
        when(questionRepository.findWholeByQuizId(1L)).thenReturn(imported.getQuestions());

        assertThat(imported.getTitle()).isEqualTo("Geografia (1)");
        assertThat(quizService.importArchive(archive, OWNER)).isSameAs(imported);
    }

    @Test
    void numberedImportTitleFitsTheLimitWithoutSplittingAnEmoji() {
        String title = "a".repeat(250) + "🙂xyz";
        var mapper = new MapperDTO(mediaStorageService);

        assertThat(mapper.importTitle(title, List.of())).isEqualTo(title);
        assertThat(mapper.importTitle(title, List.of(title))).isEqualTo("a".repeat(250) + " (1)");
    }

    private static QuizCreateDTO quiz(String title, String image) {
        return new QuizCreateDTO(
                title,
                List.of(new QuestionCreateDTO("2 + 2?", List.of(
                        new AnswerCreateDTO("4", true, null),
                        new AnswerCreateDTO("5", false, null)
                ), image)),
                null,
                null
        );
    }
}
