package net.edu.courser.quizservice;

import net.edu.courser.quizservice.repository.QuizRepository;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.transaction.annotation.Transactional;

import static org.assertj.core.api.Assertions.assertThat;

/** Needs migrated DB (ddl-auto=validate). */
@SpringBootTest(properties = "app.media.storage-path=${java.io.tmpdir}/courser-media")
class QuizServiceApplicationTests {

    @Autowired
    private QuizRepository quizRepository;

    @Test
    void contextLoads() {
    }

    @Test
    @Transactional
    void copyTitlesCanBeLockedAndReadInPostgres() {
        assertThat(quizRepository.lockCopyTitles(-1L)).isEqualTo(1);
        assertThat(quizRepository.findTitlesByOwnerUserId(-1L)).isEmpty();
    }
}
