package net.edu.courser.quizservice.repository;
import net.edu.courser.quizservice.entity.Quiz;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.stereotype.Repository;
import org.springframework.data.jpa.repository.EntityGraph;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;
import java.util.List;
import java.util.Optional;
import java.util.UUID;

@Repository
public interface QuizRepository extends JpaRepository<Quiz, Long> {
    List<Quiz> findByOwnerUserIdOrderByIdAsc(Long ownerUserId);

    @Query("select quiz.title from Quiz quiz where quiz.ownerUserId = :ownerUserId")
    List<String> findTitlesByOwnerUserId(@Param("ownerUserId") Long ownerUserId);

    /** Serialize title selection for copies created on the same account. */
    @Query(value = "select 1 from pg_advisory_xact_lock(hashtextextended('quiz-copy-title:' || cast(:ownerUserId as text), 0))",
            nativeQuery = true)
    int lockCopyTitles(@Param("ownerUserId") Long ownerUserId);

    Optional<Quiz> findByIdAndOwnerUserId(Long id, Long ownerUserId);

    /** Oldest copy when owner has multiple quizzes on one version. */
    Optional<Quiz> findFirstByOwnerUserIdAndRankingVersion_IdOrderByIdAsc(Long ownerUserId, UUID rankingVersionId);

    boolean existsByRankingVersion_IdAndOwnerUserIdNot(UUID rankingVersionId, Long ownerUserId);

    @EntityGraph(attributePaths = {
            "questions"
    })
    Optional<Quiz> findWholeQuizByIdAndOwnerUserId(Long id, Long ownerUserId);
}
