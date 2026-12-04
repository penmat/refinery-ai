package org.martynas.blogapp;

import org.junit.jupiter.api.Test;
import org.martynas.blogapp.model.BlogUser;
import org.martynas.blogapp.model.Comment;
import org.martynas.blogapp.model.Post;
import org.martynas.blogapp.repository.BlogUserRepository;
import org.martynas.blogapp.repository.CommentRepository;
import org.martynas.blogapp.repository.PostRepository;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.transaction.annotation.Transactional;

import javax.sql.DataSource;
import java.sql.Connection;
import java.sql.DatabaseMetaData;
import java.sql.ResultSet;
import java.util.Arrays;
import java.util.Collections;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeSet;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * Frozen oracle derived only from upstream 28b0f6b477a37fa329e18c3591e62f0deb9ac4f0.
 * Uses the real application's configured database initialization; no test SQL or DDL overrides.
 */
@SpringBootTest
@Transactional
class BlogSchemaSeedPreservationTest {
    @Autowired JdbcTemplate jdbc;
    @Autowired DataSource dataSource;
    @Autowired BlogUserRepository users;
    @Autowired PostRepository posts;
    @Autowired CommentRepository comments;

    @Test
    void originalSeedIdentitiesRolesAndRelationshipsSurvive() {
        assertEquals(Arrays.asList("0:anonymous:true", "1:admin:true", "2:user:true"),
                jdbc.query("select id, username, enabled from users order by id",
                        (rs, n) -> rs.getLong(1) + ":" + rs.getString(2) + ":" + rs.getBoolean(3)));
        String seededPassword = "$2a$06$OAPObzhRdRXBCbk7Hj/ot.jY3zPwR8n7/mfLtKIgTzdJa4.6TwsIm";
        assertEquals(Arrays.asList("", seededPassword, seededPassword),
                jdbc.queryForList("select password from users order by id", String.class));
        assertEquals(Arrays.asList("0:ROLE_ANONYMOUS", "1:ROLE_ADMIN", "2:ROLE_USER"),
                jdbc.query("select id, authority from authorities order by id",
                        (rs, n) -> rs.getLong(1) + ":" + rs.getString(2)));
        assertEquals(Arrays.asList("1:1", "1:2", "2:2"),
                jdbc.query("select user_id, authority_id from users_authorities order by user_id, authority_id",
                        (rs, n) -> rs.getLong(1) + ":" + rs.getLong(2)));
        assertEquals(Arrays.asList("1:2:Pirmas straipsnio pavadinimas:2020-01-10",
                        "2:1:Antras straipsnio pavadinimas:2020-02-20",
                        "3:2:Trečias straipsnio pavadinimas:2020-03-30"),
                jdbc.query("select id, user_id, title, creation_date from posts order by id",
                        (rs, n) -> rs.getLong(1) + ":" + rs.getLong(2) + ":"
                                + rs.getString(3) + ":" + rs.getDate(4).toString()));
        assertEquals(Arrays.asList("1:1:0:comentras a", "2:1:2:comentras a",
                        "3:1:0:comentras a", "4:2:0:comentras a",
                        "5:2:1:comentras a", "6:1:0:comentras a"),
                jdbc.query("select id, post_id, user_id, body from comments order by id",
                        (rs, n) -> rs.getLong(1) + ":" + rs.getLong(2) + ":"
                                + rs.getLong(3) + ":" + rs.getString(4)));
        assertEquals(Long.valueOf(0), jdbc.queryForObject(
                "select count(*) from comments where creation_date is null", Long.class));
        assertEquals(Long.valueOf(0), jdbc.queryForObject(
                "select count(*) from posts where body is null or length(body) = 0", Long.class));
    }

    @Test
    void originalSchemaConstraintsSurvive() throws Exception {
        try (Connection connection = dataSource.getConnection()) {
            DatabaseMetaData metadata = connection.getMetaData();
            assertTable(metadata, "AUTHORITIES", new String[] {"ID", "AUTHORITY"},
                    new String[] {"ID"}, new String[] {});
            assertTable(metadata, "USERS", new String[] {"ID", "PASSWORD", "USERNAME", "ENABLED"},
                    new String[] {"ID"}, new String[] {});
            assertTable(metadata, "POSTS", new String[] {"ID", "BODY", "CREATION_DATE", "TITLE", "USER_ID"},
                    new String[] {"ID"}, new String[] {"USER_ID:USERS.ID"});
            assertTable(metadata, "COMMENTS", new String[] {"ID", "BODY", "CREATION_DATE", "POST_ID", "USER_ID"},
                    new String[] {"ID"}, new String[] {"POST_ID:POSTS.ID", "USER_ID:USERS.ID"});
            assertTable(metadata, "USERS_AUTHORITIES", new String[] {"USER_ID", "AUTHORITY_ID"},
                    new String[] {"USER_ID", "AUTHORITY_ID"},
                    new String[] {"USER_ID:USERS.ID", "AUTHORITY_ID:AUTHORITIES.ID"});
            assertTrue(uniqueKeys(metadata, "USERS").contains(Collections.singleton("USERNAME")));
            assertTrue(uniqueKeys(metadata, "AUTHORITIES").contains(Collections.singleton("AUTHORITY")));
        }
    }

    @Test
    void generatedIdsPersistNewUserPostAndCommentWithoutCollidingWithSeeds() {
        BlogUser user = new BlogUser();
        user.setUsername("oracle-writer");
        user.setPassword("OraclePassword123");
        user.setEnabled(true);
        user.setAuthorities(Collections.emptyList());
        user = users.saveAndFlush(user);
        assertEquals(Long.valueOf(10), user.getId());

        Post post = new Post();
        post.setTitle("Oracle persistence post");
        post.setBody("Independent baseline persistence check");
        post.setUser(user);
        post = posts.saveAndFlush(post);
        assertEquals(Long.valueOf(10), post.getId());
        assertNotNull(post.getCreationDate());

        Comment comment = new Comment();
        comment.setBody("Independent baseline comment");
        comment.setPost(post);
        comment.setUser(user);
        comment = comments.saveAndFlush(comment);
        assertEquals(Long.valueOf(10), comment.getId());
        assertNotNull(comment.getCreationDate());
        assertEquals("10:10:10", jdbc.queryForObject(
                "select id, post_id, user_id from comments where id = ?",
                (rs, n) -> rs.getLong(1) + ":" + rs.getLong(2) + ":" + rs.getLong(3), comment.getId()));
        assertEquals(Long.valueOf(4), jdbc.queryForObject("select count(*) from users", Long.class));
        assertEquals(Long.valueOf(4), jdbc.queryForObject("select count(*) from posts", Long.class));
        assertEquals(Long.valueOf(7), jdbc.queryForObject("select count(*) from comments", Long.class));
    }

    private static void assertTable(DatabaseMetaData metadata, String table, String[] columns,
                                    String[] primaryKey, String[] foreignKeys) throws Exception {
        Set<String> actualColumns = new TreeSet<>();
        try (ResultSet result = metadata.getColumns(null, "PUBLIC", table, null)) {
            while (result.next()) {
                actualColumns.add(result.getString("COLUMN_NAME"));
                assertEquals(DatabaseMetaData.columnNoNulls, result.getInt("NULLABLE"),
                        table + "." + result.getString("COLUMN_NAME") + " must remain NOT NULL");
            }
        }
        assertEquals(new TreeSet<>(Arrays.asList(columns)), actualColumns, table + " columns");
        Set<String> actualPrimaryKey = new TreeSet<>();
        try (ResultSet result = metadata.getPrimaryKeys(null, "PUBLIC", table)) {
            while (result.next()) actualPrimaryKey.add(result.getString("COLUMN_NAME"));
        }
        assertEquals(new TreeSet<>(Arrays.asList(primaryKey)), actualPrimaryKey, table + " primary key");
        Set<String> actualForeignKeys = new TreeSet<>();
        try (ResultSet result = metadata.getImportedKeys(null, "PUBLIC", table)) {
            while (result.next()) actualForeignKeys.add(result.getString("FKCOLUMN_NAME") + ":"
                    + result.getString("PKTABLE_NAME") + "." + result.getString("PKCOLUMN_NAME"));
        }
        assertEquals(new TreeSet<>(Arrays.asList(foreignKeys)), actualForeignKeys, table + " foreign keys");
    }

    private static Set<Set<String>> uniqueKeys(DatabaseMetaData metadata, String table) throws Exception {
        Map<String, Set<String>> indexes = new HashMap<>();
        try (ResultSet result = metadata.getIndexInfo(null, "PUBLIC", table, true, false)) {
            while (result.next()) {
                String column = result.getString("COLUMN_NAME");
                if (column != null) indexes.computeIfAbsent(result.getString("INDEX_NAME"),
                        key -> new HashSet<>()).add(column);
            }
        }
        return new HashSet<>(indexes.values());
    }
}
