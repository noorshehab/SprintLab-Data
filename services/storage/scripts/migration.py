import argparse

try:
    from .db_config import DBConfig, add_arguments, config_from_namespace
except ImportError:  # direct script execution
    from db_config import DBConfig, add_arguments, config_from_namespace


# Columns the current code reads from DiagnosticThresholds. Tables created by
# the original schema only had Threshold (NOT NULL) and none of these, and
# CREATE TABLE IF NOT EXISTS leaves such tables untouched.
DIAGNOSTIC_THRESHOLD_COLUMNS = [
    ("Mean", "FLOAT NULL", "DiagnosisName"),
    ("Std", "FLOAT NULL", "Mean"),
    ("SampleSize", "INT NULL", "Std"),
    ("TestType", "VARCHAR(16) NOT NULL DEFAULT 'ci'", "Threshold"),
]


def diagnostic_threshold_upgrades(columns: dict[str, str],
                                  indexed_columns: set[str]) -> list[str]:
    """ALTER statements that bring an existing DiagnosticThresholds table up
    to the current schema. `columns` maps column name -> IS_NULLABLE.

    Only adds columns, relaxes Threshold to NULL (CI rows store no
    threshold) and adds the DiagnosisID index; never drops anything.
    Old rows get TestType 'threshold', since a NOT NULL Threshold was the
    only test they could describe.
    """
    statements = []
    had_test_type = "TestType" in columns
    for name, ddl, after in DIAGNOSTIC_THRESHOLD_COLUMNS:
        if name not in columns:
            statements.append(
                f"ALTER TABLE `DiagnosticThresholds` ADD COLUMN `{name}` {ddl} AFTER `{after}`;")
    if columns.get("Threshold") == "NO":
        statements.append(
            "ALTER TABLE `DiagnosticThresholds` MODIFY COLUMN `Threshold` FLOAT NULL;")
    if not had_test_type and "Threshold" in columns:
        statements.append(
            "UPDATE `DiagnosticThresholds` SET `TestType` = 'threshold' "
            "WHERE `Threshold` IS NOT NULL AND `Mean` IS NULL;")
    if "DiagnosisID" not in indexed_columns:
        statements.append(
            "ALTER TABLE `DiagnosticThresholds` "
            "ADD INDEX `idx_diagthresh_diagnosisid` (`DiagnosisID`);")
    return statements


def _upgrade_diagnostic_thresholds(cursor, db_name: str) -> None:
    cursor.execute(
        """
        SELECT COLUMN_NAME, IS_NULLABLE FROM information_schema.COLUMNS
        WHERE TABLE_SCHEMA = %s AND TABLE_NAME = 'DiagnosticThresholds';
        """,
        (db_name,),
    )
    columns = {row["COLUMN_NAME"]: row["IS_NULLABLE"] for row in cursor.fetchall()}
    cursor.execute(
        """
        SELECT COLUMN_NAME FROM information_schema.STATISTICS
        WHERE TABLE_SCHEMA = %s AND TABLE_NAME = 'DiagnosticThresholds'
          AND SEQ_IN_INDEX = 1;
        """,
        (db_name,),
    )
    indexed = {row["COLUMN_NAME"] for row in cursor.fetchall()}
    for statement in diagnostic_threshold_upgrades(columns, indexed):
        print(f"Upgrading DiagnosticThresholds: {statement}")
        cursor.execute(statement)


def run_migration(host: str | None = None, user: str | None = None,
                  password: str | None = None, port: int | str | None = None,
                  db_name: str | None = None):
    cfg = DBConfig.from_values(
        host=host, user=user, password=password, port=port, db_name=db_name)
    db_name = cfg.db_name

    print(f"Connecting to MySQL server at {cfg.host}:{cfg.port}...")
    conn = cfg.connect(include_database=False)

    table_queries = [
        # 1. Curriculum Hierarchy
        (
            "Unit",
            """
            CREATE TABLE IF NOT EXISTS `Unit` (
                `UnitVersionID` VARCHAR(64) PRIMARY KEY,
                `UnitID` VARCHAR(64) NOT NULL,
                `Language` VARCHAR(16) NOT NULL DEFAULT 'en',
                `Curriculum` VARCHAR(64) NOT NULL,
                `Grade` VARCHAR(32) NOT NULL,
                `UnitName` VARCHAR(255) NOT NULL,
                `UnitContent` TEXT,
                `ValidFrom` DATETIME DEFAULT CURRENT_TIMESTAMP,
                `ValidTo` DATETIME NULL,
                `Current` BOOLEAN DEFAULT TRUE
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
            """
        ),
        (
            "Lesson",
            """
            CREATE TABLE IF NOT EXISTS `Lesson` (
                `LessonVersionID` VARCHAR(64) PRIMARY KEY,
                `UnitID` VARCHAR(64) NOT NULL,
                `LessonID` VARCHAR(64) NOT NULL,
                `LessonName` VARCHAR(255) NOT NULL,
                `LessonContent` TEXT,
                `ValidFrom` DATETIME DEFAULT CURRENT_TIMESTAMP,
                `ValidTo` DATETIME NULL,
                `Current` BOOLEAN DEFAULT TRUE
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
            """
        ),
        (
            "LearningObjective",
            """
            CREATE TABLE IF NOT EXISTS `LearningObjective` (
                `LearningObjectiveVersionID` VARCHAR(64) PRIMARY KEY,
                `LessonID` VARCHAR(64) NOT NULL,
                `LearningObjectiveID` VARCHAR(64) NOT NULL,
                `LearningObjectiveContent` TEXT,
                `ValidFrom` DATETIME DEFAULT CURRENT_TIMESTAMP,
                `ValidTo` DATETIME NULL,
                `Current` BOOLEAN DEFAULT TRUE
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
            """
        ),
        (
            "SkillCluster",
            """
            CREATE TABLE IF NOT EXISTS `SkillCluster` (
                `SkillClusterVersionID` VARCHAR(64) PRIMARY KEY,
                `SkillClusterID` VARCHAR(64) NOT NULL,
                `LessonID` VARCHAR(64) NOT NULL,
                `UnitID` VARCHAR(64) NULL,
                `LearningObjectiveID` VARCHAR(64) NULL,
                `SkillClusterContent` TEXT,
                `ValidFrom` DATETIME DEFAULT CURRENT_TIMESTAMP,
                `ValidTo` DATETIME NULL,
                `Current` BOOLEAN DEFAULT TRUE,
                INDEX `idx_skillcluster_logical` (`SkillClusterID`, `Current`)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
            """
        ),
        (
            "skill_similarities",
            """
            CREATE TABLE IF NOT EXISTS `skill_similarities` (
                `skill_id` VARCHAR(64) NOT NULL,
                `similar_skill_id` VARCHAR(64) NOT NULL,
                PRIMARY KEY (`skill_id`, `similar_skill_id`),
                INDEX `idx_skill_similarities_skill` (`skill_id`),
                INDEX `idx_skill_similarities_similar` (`similar_skill_id`)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
            """
        ),

        # 2. Questions, Options, Diagnostics & Prerequisites
        (
            "QuestionContent",
            """
            CREATE TABLE IF NOT EXISTS `QuestionContent` (
                `QuestionID` VARCHAR(64) PRIMARY KEY,
                `SkillClusterID` VARCHAR(64) NOT NULL,
                `QuestionText` TEXT NOT NULL,
                `Explanation` TEXT NOT NULL,
                `QuestionType` VARCHAR(64) NOT NULL,
                `Current` BOOLEAN DEFAULT TRUE,
                INDEX `idx_questioncontent_skill` (`SkillClusterID`)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
            """
        ),
        (
            "Options",
            """
            CREATE TABLE IF NOT EXISTS `Options` (
                `OptionID` VARCHAR(64) PRIMARY KEY,
                `QuestionID` VARCHAR(64) NOT NULL,
                `OptionText` TEXT NOT NULL,
                `IsCorrect` BOOLEAN NOT NULL DEFAULT FALSE,
                `DisplayOrder` INT DEFAULT 0,
                `ContentGapType` VARCHAR(128) NULL,
                `MisconceptionTag` VARCHAR(255) NULL,
                `DistractorReadingTrap` VARCHAR(128) NULL,
                `DistractorImpulsive` BOOLEAN DEFAULT FALSE,
                FOREIGN KEY (`QuestionID`) REFERENCES `QuestionContent`(`QuestionID`) ON DELETE CASCADE
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
            """
        ),
        (
            "QuestionDiagnostics",
            """
            CREATE TABLE IF NOT EXISTS `QuestionDiagnostics` (
                `DiagnosticsVersion` VARCHAR(64) PRIMARY KEY,
                `QuestionID` VARCHAR(64) NOT NULL,
                `SkillClusterID` VARCHAR(64) NULL,
                `BloomTax` VARCHAR(64) NULL,
                `TheoreticalTime` FLOAT NULL,
                `VariablesCount` INT DEFAULT 0,
                `LogicalSteps` INT DEFAULT 0,
                `TrickQuestion` BOOLEAN DEFAULT FALSE,
                `VisualDependancy` BOOLEAN DEFAULT FALSE,
                `RealWorldContext` BOOLEAN DEFAULT FALSE,
                `MultiConceptFlag` BOOLEAN DEFAULT FALSE,
                `CognitiveLoadIndex` INT NULL,
                `TimePressureIndex` INT NULL,
                `LanguageChallenging` BOOLEAN DEFAULT FALSE,
                `LanguageChallengeType` VARCHAR(128) NULL,
                `ReasoningLevel` VARCHAR(64) NULL,
                `LanguageLevel` VARCHAR(64) NULL,
                `DifficultyLevel` FLOAT DEFAULT 0.0,
                `p_g` FLOAT DEFAULT 0.0,
                `p_t` FLOAT DEFAULT 0.0,
                `p_s` FLOAT DEFAULT 0.0,
                `ValidFrom` DATETIME DEFAULT CURRENT_TIMESTAMP,
                `ValidTo` DATETIME NULL,
                `Current` BOOLEAN DEFAULT TRUE,
                FOREIGN KEY (`QuestionID`) REFERENCES `QuestionContent`(`QuestionID`) ON DELETE CASCADE
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
            """
        ),
        (
            "PrerequisiteConcepts",
            """
            CREATE TABLE IF NOT EXISTS `PrerequisiteConcepts` (
                `QuestionID` VARCHAR(64) NOT NULL,
                `SkillClusterID` VARCHAR(64) NOT NULL,
                PRIMARY KEY (`QuestionID`, `SkillClusterID`),
                FOREIGN KEY (`QuestionID`) REFERENCES `QuestionContent`(`QuestionID`) ON DELETE CASCADE,
                INDEX `idx_prereq_skill` (`SkillClusterID`)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
            """
        ),

        # 3. Match, Student, and Response Tables
        (
            "Match",
            """
            CREATE TABLE IF NOT EXISTS `Match` (
                `MatchID` VARCHAR(64) PRIMARY KEY,
                `CreatedTimeStamp` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                `MatchType` VARCHAR(64) NOT NULL,
                `NumParticipants` INT DEFAULT 1
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
            """
        ),
        (
            "Student",
            """
            CREATE TABLE IF NOT EXISTS `Student` (
                `StudentID` VARCHAR(64) PRIMARY KEY,
                `GradeBand` VARCHAR(32) NOT NULL DEFAULT '',
                `Curriculum` VARCHAR(64) NOT NULL DEFAULT ''
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
            """
        ),
        (
            "Response",
            """
            CREATE TABLE IF NOT EXISTS `Response` (
                `MatchID` VARCHAR(64) NOT NULL,
                `StudentID` VARCHAR(64) NOT NULL,
                `QuestionID` VARCHAR(64) NOT NULL,
                `StressTriggers` INT DEFAULT 0,
                `OptionID` VARCHAR(64) NULL,
                `Error` BOOLEAN DEFAULT FALSE,
                `HintsUsed` INT DEFAULT 0,
                `TimeOut` BOOLEAN DEFAULT FALSE,
                `ResponseTime` FLOAT DEFAULT 0.0,
                `Seq` BIGINT NOT NULL AUTO_INCREMENT,
                PRIMARY KEY (`MatchID`, `StudentID`, `QuestionID`),
                UNIQUE KEY `uq_response_seq` (`Seq`),
                FOREIGN KEY (`MatchID`) REFERENCES `Match`(`MatchID`) ON DELETE CASCADE,
                FOREIGN KEY (`StudentID`) REFERENCES `Student`(`StudentID`) ON DELETE CASCADE,
                FOREIGN KEY (`QuestionID`) REFERENCES `QuestionContent`(`QuestionID`) ON DELETE CASCADE,
                FOREIGN KEY (`OptionID`) REFERENCES `Options`(`OptionID`) ON DELETE SET NULL
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
            """
        ),
        (
            "ResponseAnswerTag",
            """
            CREATE TABLE IF NOT EXISTS `ResponseAnswerTag` (
                `MatchID` VARCHAR(64) NOT NULL,
                `StudentID` VARCHAR(64) NOT NULL,
                `QuestionID` VARCHAR(64) NOT NULL,
                `AnswerTag` VARCHAR(128) NOT NULL,
                PRIMARY KEY (`MatchID`, `StudentID`, `QuestionID`, `AnswerTag`),
                FOREIGN KEY (`MatchID`, `StudentID`, `QuestionID`)
                    REFERENCES `Response`(`MatchID`, `StudentID`, `QuestionID`)
                    ON DELETE CASCADE,
                INDEX `idx_response_atag` (`AnswerTag`)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
            """
        ),

        # 4. Student Class & Mastery Levels
        (
            "StudentClass",
            """
            CREATE TABLE IF NOT EXISTS `StudentClass` (
                `StudentID` VARCHAR(64) NOT NULL,
                `ClassID` VARCHAR(64) NOT NULL,
                PRIMARY KEY (`StudentID`, `ClassID`),
                FOREIGN KEY (`StudentID`) REFERENCES `Student`(`StudentID`) ON DELETE CASCADE
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
            """
        ),
        (
            "StudentMasteryLevels",
            """
            CREATE TABLE IF NOT EXISTS `StudentMasteryLevels` (
                `StudentID` VARCHAR(64) NOT NULL,
                `SkillClusterID` VARCHAR(64) NOT NULL,
                `Mastery` FLOAT DEFAULT 0.0,
                `ContentGap` BOOLEAN DEFAULT FALSE,
                `ContentGapType` VARCHAR(128) NULL,
                `Timestamp` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                `Current` BOOLEAN DEFAULT TRUE,
                PRIMARY KEY (`StudentID`, `SkillClusterID`, `Timestamp`),
                FOREIGN KEY (`StudentID`) REFERENCES `Student`(`StudentID`) ON DELETE CASCADE,
                INDEX `idx_mastery_skill` (`SkillClusterID`)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
            """
        ),

        # 5. Diagnostic Thresholds, Student Diagnostics & Treatments
        (
            "DiagnosticThresholds",
            """
            CREATE TABLE IF NOT EXISTS `DiagnosticThresholds` (
                `DiagnosisVersionID` VARCHAR(64) PRIMARY KEY,
                `DiagnosisID` VARCHAR(64) NOT NULL,
                `DiagnosisName` VARCHAR(128) NOT NULL,
                `Mean` FLOAT NULL,
                `Std` FLOAT NULL,
                `SampleSize` INT NULL,
                `Threshold` FLOAT NULL,
                `TestType` VARCHAR(16) NOT NULL DEFAULT 'ci',
                `ValidFrom` DATETIME DEFAULT CURRENT_TIMESTAMP,
                `ValidTo` DATETIME NULL,
                `Current` BOOLEAN DEFAULT TRUE,
                INDEX `idx_diagthresh_diagnosisid` (`DiagnosisID`)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
            """
        ),
        (
            "StudentDiagnostics",
            """
            CREATE TABLE IF NOT EXISTS `StudentDiagnostics` (
                `StudentID` VARCHAR(64) NOT NULL,
                `DiagnosisID` VARCHAR(64) NOT NULL,
                `Delta` FLOAT DEFAULT 0.0,
                `Timestamp` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                `Current` BOOLEAN DEFAULT TRUE,
                PRIMARY KEY (`StudentID`, `DiagnosisID`, `Timestamp`),
                FOREIGN KEY (`StudentID`) REFERENCES `Student`(`StudentID`) ON DELETE CASCADE
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
            """
        ),
        (
            # one row per behavioral-diagnosis run, including runs that find
            # nothing: the history the treatment bands read the latest
            # deltas from (engine-named keys, e.g. attention, stress_ratio)
            "StudentDiagnosisRuns",
            """
            CREATE TABLE IF NOT EXISTS `StudentDiagnosisRuns` (
                `StudentID` VARCHAR(64) NOT NULL,
                `RunTimestamp` DATETIME(6) NOT NULL,
                `Diagnoses` TEXT NOT NULL,
                `Deltas` TEXT NOT NULL,
                PRIMARY KEY (`StudentID`, `RunTimestamp`),
                FOREIGN KEY (`StudentID`) REFERENCES `Student`(`StudentID`) ON DELETE CASCADE
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
            """
        ),
        (
            "Treatment",
            """
            CREATE TABLE IF NOT EXISTS `Treatment` (
                `StudentID` VARCHAR(64) NOT NULL,
                `DiagnosisID` VARCHAR(64) NOT NULL,
                `QuestionAttribute` VARCHAR(64) NOT NULL,
                `Value` VARCHAR(128) NOT NULL,
                `QueryOperator` VARCHAR(16) NOT NULL DEFAULT '=',
                PRIMARY KEY (`StudentID`, `DiagnosisID`, `QuestionAttribute`),
                FOREIGN KEY (`StudentID`) REFERENCES `Student`(`StudentID`) ON DELETE CASCADE
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
            """
        ),

        (
            "BanditContextStats",
            """
            CREATE TABLE IF NOT EXISTS `BanditContextStats` (
                `ContextKey` VARCHAR(32) PRIMARY KEY,
                `Count` INT NOT NULL DEFAULT 0,
                `MeanReward` FLOAT NOT NULL DEFAULT 0.0,
                `M2` FLOAT NOT NULL DEFAULT 0.0,
                `UpdatedAt` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
                    ON UPDATE CURRENT_TIMESTAMP
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
            """
        ),

        # 6. Hints Tables
        (
            "pre_hints",
            """
            CREATE TABLE IF NOT EXISTS `pre_hints` (
                `hint_id` VARCHAR(64) PRIMARY KEY,
                `hint_text` TEXT NOT NULL,
                `diagnosis` VARCHAR(64) NOT NULL,
                `hint_type` VARCHAR(64) DEFAULT 'diagnosis',
                INDEX `idx_pre_hints_diagnosis` (`diagnosis`),
                FOREIGN KEY (`diagnosis`) REFERENCES `DiagnosticThresholds`(`DiagnosisID`)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
            """
        ),
        (
            "post_hints",
            """
            CREATE TABLE IF NOT EXISTS `post_hints` (
                `hint_id` VARCHAR(64) PRIMARY KEY,
                `hint_text` TEXT NOT NULL,
                `question_id` VARCHAR(64) NOT NULL,
                `hint_order` INT DEFAULT 0,
                FOREIGN KEY (`question_id`) REFERENCES `QuestionContent`(`QuestionID`) ON DELETE CASCADE
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
            """
        ),
        (
            "PostFeedbackCache",
            """
            CREATE TABLE IF NOT EXISTS `PostFeedbackCache` (
                `CacheKey` CHAR(64) NOT NULL PRIMARY KEY,
                `PipelineType` VARCHAR(64) NOT NULL,
                `TemplateVersion` VARCHAR(64) NOT NULL,
                `Model` VARCHAR(128) NOT NULL,
                `QuestionID` VARCHAR(64) NULL,
                `AnswerID` VARCHAR(64) NULL,
                `PostFeedback` LONGTEXT NOT NULL,
                `CreatedAt` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                INDEX `idx_postfeedback_pipeline` (`PipelineType`),
                INDEX `idx_postfeedback_question` (`QuestionID`)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
            """
        ),
    ]

    try:
        with conn.cursor() as cursor:
            print(f"Ensuring database `{db_name}` exists...")
            cursor.execute(
                f"CREATE DATABASE IF NOT EXISTS `{db_name}` CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;"
            )
            cursor.execute(
                f"ALTER DATABASE `{db_name}` CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;"
            )
            cursor.execute(f"USE `{db_name}`;")

            for table_name, query in table_queries:
                print(f"Creating table `{table_name}`...")
                cursor.execute(query)
                if table_name == "DiagnosticThresholds":
                    # before pre_hints, whose FK needs the DiagnosisID index
                    _upgrade_diagnostic_thresholds(cursor, db_name)

            # Response.Seq records the order answers were stored in. Without
            # it MySQL returned a match's answers sorted by QuestionID, which
            # scrambled where in the match each error fell (the per-match
            # attention measure). Existing rows are numbered in key order;
            # every new answer gets the next number.
            cursor.execute(
                """
                SELECT COUNT(*) AS n FROM information_schema.COLUMNS
                WHERE TABLE_SCHEMA = %s AND TABLE_NAME = 'Response'
                  AND COLUMN_NAME = 'Seq';
                """,
                (db_name,),
            )
            if cursor.fetchone()["n"] == 0:
                print("Adding Response.Seq (answer order)...")
                cursor.execute(
                    "ALTER TABLE `Response` ADD COLUMN `Seq` BIGINT NOT NULL AUTO_INCREMENT, "
                    "ADD UNIQUE KEY `uq_response_seq` (`Seq`);")

            # Bring pre-existing QuestionDiagnostics tables in line with the
            # current schema (CREATE TABLE IF NOT EXISTS is a no-op for them).
            cursor.execute(
                """
                SELECT COUNT(*) AS n FROM information_schema.COLUMNS
                WHERE TABLE_SCHEMA = %s AND TABLE_NAME = 'QuestionDiagnostics'
                  AND COLUMN_NAME = 'LanguageChallenging';
                """,
                (db_name,),
            )
            if cursor.fetchone()["n"] == 0:
                print("Adding QuestionDiagnostics.LanguageChallenging...")
                cursor.execute(
                    "ALTER TABLE `QuestionDiagnostics` "
                    "ADD COLUMN `LanguageChallenging` BOOLEAN DEFAULT FALSE "
                    "AFTER `CognitiveLoadIndex`;"
                )

            cursor.execute(
                """
                SELECT COUNT(*) AS n FROM information_schema.COLUMNS
                WHERE TABLE_SCHEMA = %s AND TABLE_NAME = 'QuestionDiagnostics'
                  AND COLUMN_NAME = 'TimePressureIndex';
                """,
                (db_name,),
            )
            if cursor.fetchone()["n"] == 0:
                print("Adding QuestionDiagnostics.TimePressureIndex...")
                cursor.execute(
                    "ALTER TABLE `QuestionDiagnostics` "
                    "ADD COLUMN `TimePressureIndex` INT NULL "
                    "AFTER `CognitiveLoadIndex`;"
                )

            # Explanation is mandatory on every question.
            cursor.execute(
                """
                SELECT COUNT(*) AS n FROM information_schema.COLUMNS
                WHERE TABLE_SCHEMA = %s AND TABLE_NAME = 'QuestionContent'
                  AND COLUMN_NAME = 'Explanation';
                """,
                (db_name,),
            )
            if cursor.fetchone()["n"] == 0:
                print("Adding QuestionContent.Explanation...")
                cursor.execute(
                    "ALTER TABLE `QuestionContent` "
                    "ADD COLUMN `Explanation` TEXT NOT NULL "
                    "AFTER `QuestionText`;"
                )

            # Optional misconception tag on each option.
            cursor.execute(
                """
                SELECT COUNT(*) AS n FROM information_schema.COLUMNS
                WHERE TABLE_SCHEMA = %s AND TABLE_NAME = 'Options'
                  AND COLUMN_NAME = 'MisconceptionTag';
                """,
                (db_name,),
            )
            if cursor.fetchone()["n"] == 0:
                print("Adding Options.MisconceptionTag...")
                cursor.execute(
                    "ALTER TABLE `Options` "
                    "ADD COLUMN `MisconceptionTag` VARCHAR(255) NULL "
                    "AFTER `ContentGapType`;"
                )

            # Backfill multi-valued ATags from the selected option diagnostics.
            cursor.execute(
                """
                INSERT IGNORE INTO `ResponseAnswerTag`
                    (MatchID, StudentID, QuestionID, AnswerTag)
                SELECT r.MatchID, r.StudentID, r.QuestionID, 'Distractor_Impulsive'
                FROM `Response` r
                JOIN `Options` o ON o.OptionID = r.OptionID
                WHERE r.Error = TRUE AND o.DistractorImpulsive = TRUE;
                """
            )
            cursor.execute(
                """
                INSERT IGNORE INTO `ResponseAnswerTag`
                    (MatchID, StudentID, QuestionID, AnswerTag)
                SELECT r.MatchID, r.StudentID, r.QuestionID, 'Distractor_Reading_Trap'
                FROM `Response` r
                JOIN `Options` o ON o.OptionID = r.OptionID
                WHERE r.Error = TRUE
                  AND o.DistractorReadingTrap IS NOT NULL
                  AND o.DistractorReadingTrap NOT IN ('', 'False', 'false', '0');
                """
            )
            cursor.execute(
                """
                INSERT IGNORE INTO `ResponseAnswerTag`
                    (MatchID, StudentID, QuestionID, AnswerTag)
                SELECT r.MatchID, r.StudentID, r.QuestionID, o.ContentGapType
                FROM `Response` r
                JOIN `Options` o ON o.OptionID = r.OptionID
                WHERE r.Error = TRUE
                  AND o.ContentGapType IS NOT NULL
                  AND o.ContentGapType <> 'None';
                """
            )

            cursor.execute("SHOW TABLES;")
            existing_tables = [list(row.values())[0] for row in cursor.fetchall()]
            print(f"\nSuccessfully verified {len(existing_tables)} tables in `{db_name}`.")
    finally:
        conn.close()

def main(argv=None):
    parser = add_arguments(argparse.ArgumentParser(description="Create SprintLab MySQL tables"))
    args = parser.parse_args(argv)
    run_migration(**vars(config_from_namespace(args)))


if __name__ == "__main__":
    main()