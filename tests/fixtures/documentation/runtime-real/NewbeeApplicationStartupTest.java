package refinery.verification;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.file.Files;
import java.nio.file.Path;
import java.sql.Connection;
import java.util.Map;
import java.util.Properties;
import java.util.Set;
import java.util.TreeSet;
import java.util.concurrent.atomic.AtomicInteger;
import javax.sql.DataSource;
import org.apache.ibatis.session.SqlSessionFactory;
import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;
import org.springframework.boot.SpringBootVersion;
import org.springframework.boot.builder.SpringApplicationBuilder;
import org.springframework.boot.web.servlet.context.ServletWebServerApplicationContext;
import org.springframework.context.ConfigurableApplicationContext;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.jdbc.datasource.AbstractDataSource;
import static org.junit.jupiter.api.Assertions.*;

/** Full real application context; the sole replacement is a never-connect DataSource. */
class NewbeeApplicationStartupTest {
    static final Path output = Path.of(System.getProperty("refinery.artifacts"));
    static final ObjectMapper json = new ObjectMapper();
    static final AtomicInteger connectionAttempts = new AtomicInteger();
    static ConfigurableApplicationContext context;

    static class NeverConnectDataSource extends AbstractDataSource {
        @Override
        public Connection getConnection() {
            connectionAttempts.incrementAndGet();
            throw new AssertionError("This startup probe must never connect to a database");
        }
        @Override
        public Connection getConnection(String username, String password) { return getConnection(); }
    }

    @Configuration(proxyBeanMethods = false)
    static class NoDatabaseConfiguration {
        @Bean
        DataSource dataSource() { return new NeverConnectDataSource(); }
    }

    @BeforeAll
    static void startActualApplication() throws Exception {
        assertEquals(21, Runtime.version().feature());
        Files.createDirectories(output);
        write("runtime.json", Map.of(
                "javaVersion", System.getProperty("java.version"),
                "javaHome", System.getProperty("java.home"),
                "springBootVersion", SpringBootVersion.getVersion(),
                "mybatisStarterVersion", version("org.mybatis.spring.boot", "mybatis-spring-boot-autoconfigure"),
                "mybatisSpringVersion", version("org.mybatis", "mybatis-spring")));
        // All real controllers, services, mappers, MVC and token resolvers are
        // component-scanned by the actual application. Original credentials are
        // never loaded; only the public mapper resource location is restored.
        context = new SpringApplicationBuilder(
                Class.forName("ltd.newbee.mall.NewBeeMallAPIApplication"), NoDatabaseConfiguration.class)
                .run("--server.port=0", "--spring.main.banner-mode=off",
                        "--spring.config.location=optional:file:" + output.resolve("empty-config") + "/",
                        "--spring.sql.init.mode=never",
                        "--mybatis.mapper-locations=classpath:mapper/*Mapper.xml");
    }

    @AfterAll
    static void stop() throws Exception {
        if (context != null) context.close();
        write("database-isolation.json", Map.of("connectionAttempts", connectionAttempts.get(),
                "realDatabaseConfigured", false, "serviceMocks", 0));
    }

    @Test
    void bindsAllActualMappersWithoutDatabaseConnections() throws Exception {
        SqlSessionFactory factory = context.getBean(SqlSessionFactory.class);
        assertInstanceOf(NeverConnectDataSource.class, context.getBean(DataSource.class));
        assertSame(context.getBean(DataSource.class), factory.getConfiguration().getEnvironment().getDataSource());
        Set<String> mappers = new TreeSet<>();
        factory.getConfiguration().getMapperRegistry().getMappers().forEach(type -> {
            mappers.add(type.getName());
            assertNotNull(context.getBean(type));
        });
        assertEquals(13, mappers.size());
        assertTrue(factory.getConfiguration().hasStatement("ltd.newbee.mall.dao.MallUserMapper.selectByPrimaryKey"));
        assertEquals(0, connectionAttempts.get());
        write("mappers.json", mappers);
    }

    @Test
    void servesAllOriginalDocumentationWithActualMvcAndServices() throws Exception {
        int port = ((ServletWebServerApplicationContext) context).getWebServer().getPort();
        try (HttpClient client = HttpClient.newHttpClient()) {
            var response = client.send(HttpRequest.newBuilder(
                    URI.create("http://localhost:" + port + "/v3/api-docs")).GET().build(),
                    HttpResponse.BodyHandlers.ofString());
            Files.writeString(output.resolve("api-docs.json"), response.body());
            assertEquals(200, response.statusCode());
            JsonNode docs = json.readTree(response.body());
            Set<String> actual = new TreeSet<>();
            docs.path("paths").fields().forEachRemaining(path -> path.getValue().fieldNames().forEachRemaining(method -> {
                if (Set.of("get", "post", "put", "patch", "delete", "head", "options", "trace").contains(method)) {
                    actual.add(method.toUpperCase(java.util.Locale.ROOT) + " " + path.getKey());
                }
            }));
            Set<String> original = new TreeSet<>();
            json.readTree(output.resolve("baseline.json").toFile()).path("routes")
                    .forEach(value -> original.add(value.asText()));
            assertEquals(original, actual);
            assertEquals(62, actual.size());
            assertEquals("用户信息", docs.path("paths").path("/api/v1/user/info").path("put")
                    .path("requestBody").path("description").asText());
            assertEquals("订单参数", docs.path("paths").path("/api/v1/saveOrder").path("post")
                    .path("requestBody").path("description").asText());
            assertEquals(0, connectionAttempts.get());
            write("documented-routes.json", actual);
        }
    }

    static String version(String group, String artifact) throws Exception {
        Properties properties = new Properties();
        try (var stream = NewbeeApplicationStartupTest.class.getClassLoader().getResourceAsStream(
                "META-INF/maven/" + group + "/" + artifact + "/pom.properties")) {
            assertNotNull(stream);
            properties.load(stream);
        }
        return properties.getProperty("version");
    }

    static void write(String filename, Object value) throws Exception {
        Files.writeString(output.resolve(filename), json.writerWithDefaultPrettyPrinter().writeValueAsString(value));
    }
}
