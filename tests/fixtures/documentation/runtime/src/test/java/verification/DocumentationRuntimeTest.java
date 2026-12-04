package verification;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.HashSet;
import java.util.Set;
import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;
import org.springframework.boot.SpringBootConfiguration;
import org.springframework.boot.autoconfigure.EnableAutoConfiguration;
import org.springframework.boot.builder.SpringApplicationBuilder;
import org.springframework.boot.web.servlet.context.ServletWebServerApplicationContext;
import org.springframework.context.ConfigurableApplicationContext;
import org.springframework.web.servlet.mvc.method.annotation.RequestMappingHandlerMapping;
import static org.junit.jupiter.api.Assertions.*;

class DocumentationRuntimeTest {
    static ConfigurableApplicationContext context;
    static JsonNode docs;
    static final String scenario = System.getProperty("runtime.scenario");
    static final boolean mall = "newbee".equals(scenario);

    @SpringBootConfiguration
    @EnableAutoConfiguration
    static class RuntimeApplication {}

    @BeforeAll
    static void requestActualDefaultEndpoint() throws Exception {
        assertEquals(21, Runtime.version().feature(), "The executed test JVM must be Java 21");
        Files.writeString(Path.of("java-runtime.json"), new ObjectMapper().writeValueAsString(
                java.util.Map.of("version", System.getProperty("java.version"),
                        "home", System.getProperty("java.home"))));
        Class<?> config = Class.forName(mall ? "ltd.newbee.mall.config.Swagger3Config"
                : "com.dxbair.services.flightbooking.SwaggerConfig");
        Class<?> controller = Class.forName(mall ? "ltd.newbee.mall.api.MallController"
                : "com.dxbair.services.flightbooking.FlightController");
        context = new SpringApplicationBuilder(RuntimeApplication.class, config, controller,
                outside.OutsideController.class)
                .properties("server.port=0", "spring.main.banner-mode=off")
                .run();
        int port = ((ServletWebServerApplicationContext) context).getWebServer().getPort();
        try (HttpClient client = HttpClient.newHttpClient()) {
            var response = client.send(HttpRequest.newBuilder(
                    URI.create("http://localhost:" + port + "/v3/api-docs")).GET().build(),
                    HttpResponse.BodyHandlers.ofString());
            Files.writeString(Path.of("api-docs.json"), response.body());
            assertEquals(200, response.statusCode());
            docs = new ObjectMapper().readTree(response.body());
            assertTrue(docs.path("openapi").asText().startsWith("3."));
        }
    }

    @AfterAll
    static void closeApplication() { if (context != null) context.close(); }

    @Test
    void preservesOriginalApiInfo() {
        JsonNode info = docs.path("info");
        assertEquals(mall ? "新蜂商城接口文档" : "Flight Booking REST API", info.path("title").asText());
        assertEquals(mall ? "swagger接口文档" : "Flight Booking REST API Documentatoion", info.path("description").asText());
        assertEquals(mall ? "2.0" : "API TOS", info.path("version").asText());
        if (!mall) {
            assertEquals("Terms of service", info.path("termsOfService").asText());
            assertEquals("Shameer Kunjumohamed", info.path("contact").path("name").asText());
            assertEquals("www.sameerean.com", info.path("contact").path("url").asText());
            assertEquals("sameerean@gmail.com", info.path("contact").path("email").asText());
            assertEquals("License of API", info.path("license").path("name").asText());
            assertEquals("API license URL", info.path("license").path("url").asText());
        }
    }

    @Test
    void filtersDefaultDocumentationWithoutRemovingApplicationRoutes() {
        Set<String> paths = new HashSet<>();
        docs.path("paths").fieldNames().forEachRemaining(paths::add);
        Set<String> expected = mall ? Set.of("/api/v1/goods", "/api/v1/admin", "/api/v1/users", "/api/v1/orders")
                : "flight-ant".equals(scenario) ? Set.of("/api/flights")
                : Set.of("/api/flights", "/internal/status");
        assertEquals(expected, paths);
        Set<String> registeredPaths = new HashSet<>();
        context.getBean("requestMappingHandlerMapping", RequestMappingHandlerMapping.class)
                .getHandlerMethods().keySet().forEach(mapping -> registeredPaths.addAll(mapping.getPatternValues()));
        assertTrue(registeredPaths.contains("/api/outside"), "Negative route must really be registered");
        if (!mall) assertTrue(registeredPaths.contains("/internal/status"));
    }

    @Test
    void preservesUnicodeEscapesTagsOperationsAndParameterDescriptions() {
        JsonNode operation = docs.path("paths").path(mall ? "/api/v1/goods" : "/api/flights").path("get");
        assertEquals(mall ? "商品查询" : "查询航班", operation.path("summary").asText());
        assertEquals(mall ? "登录后查询\n保留 \"引号\" 和 \\ 路径" : "Notes: \"quoted\"\n路径 C:\\flights; 航班", operation.path("description").asText());
        Set<String> tags = new HashSet<>();
        operation.path("tags").forEach(tag -> tags.add(tag.asText()));
        assertEquals(mall ? Set.of("新蜂商城 \"接口\"") : Set.of("航班 \"查询\"", "Booking"), tags);
        JsonNode query = parameter(operation, mall ? "keyword" : "destination");
        assertEquals("query", query.path("in").asText());
        assertEquals(mall ? "搜索关键字" : "目的地 \"机场\"", query.path("description").asText());
    }

    @Test
    void preservesSchemaPropertyDescriptions() {
        JsonNode schemas = docs.path("components").path("schemas");
        JsonNode response = schemas.path(mall ? "GoodsResponse" : "FlightResponse");
        assertEquals(mall ? "商品名称 \"中文\"\\suffix" : "航班号 \"编号\"\\suffix",
                response.path("properties").path(mall ? "goodsName" : "flightNumber").path("description").asText());
        if (mall) {
            assertEquals("用户信息", docs.path("paths").path("/api/v1/users").path("post").path("requestBody").path("description").asText());
            assertEquals("订单参数", docs.path("paths").path("/api/v1/orders").path("post").path("requestBody").path("description").asText());
            assertFalse(schemas.path("Body").has("description"), "Operation descriptions must not leak into a shared schema");
        }
    }

    @Test
    void preservesGlobalParametersAndIgnoredArgumentTypes() {
        for (JsonNode path : docs.path("paths")) {
            JsonNode operation = path.has("get") ? path.path("get") : path.path("post");
            if (mall) {
                JsonNode token = parameter(operation, "token");
                assertEquals("header", token.path("in").asText());
                assertTrue(token.has("required"));
                assertFalse(token.path("required").asBoolean());
                assertEquals("string", token.path("schema").path("type").asText());
                assertEquals("登录认证token", token.path("description").asText());
                if (path.has("get")) assertFalse(operation.has("requestBody"));
                for (JsonNode parameter : operation.path("parameters")) {
                    assertTrue(Set.of("keyword", "token").contains(parameter.path("name").asText()), parameter.toString());
                }
            } else {
                for (JsonNode parameter : operation.path("parameters")) assertNotEquals("token", parameter.path("name").asText());
            }
        }
        assertFalse(docs.path("components").path("schemas").has("MallUser"));
        assertFalse(docs.path("components").path("schemas").has("AdminUserToken"));
    }

    static JsonNode parameter(JsonNode operation, String name) {
        JsonNode found = null;
        for (JsonNode parameter : operation.path("parameters")) {
            if (name.equals(parameter.path("name").asText())) {
                assertNull(found, "Duplicate parameter: " + name);
                found = parameter;
            }
        }
        assertNotNull(found, "Missing parameter: " + name);
        return found;
    }
}
