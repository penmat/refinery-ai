package refinery.verification;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.beans.Introspector;
import java.lang.annotation.Annotation;
import java.lang.reflect.Constructor;
import java.lang.reflect.Field;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Properties;
import java.util.Set;
import java.util.TreeSet;
import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.support.DefaultListableBeanFactory;
import org.springframework.beans.factory.support.RootBeanDefinition;
import org.springframework.boot.SpringBootVersion;
import org.springframework.boot.autoconfigure.EnableAutoConfiguration;
import org.springframework.boot.builder.SpringApplicationBuilder;
import org.springframework.boot.web.servlet.context.ServletWebServerApplicationContext;
import org.springframework.context.ConfigurableApplicationContext;
import org.springframework.context.annotation.ClassPathScanningCandidateComponentProvider;
import org.springframework.context.annotation.Configuration;
import org.springframework.core.type.filter.AnnotationTypeFilter;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMethod;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.servlet.mvc.method.annotation.RequestMappingHandlerMapping;
import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verifyNoInteractions;

/** Runs the actual migrated app classes; only business collaborators are doubled. */
class RealDocumentationTest {
    static final String project = System.getProperty("refinery.project");
    static final boolean mall = "newbee".equals(project);
    static final String rootPackage = mall ? "ltd.newbee.mall" : "com.dxbair.services.flightbooking";
    static final String controllerPackage = mall ? rootPackage + ".api" : rootPackage;
    static final Path artifacts = Path.of(System.getProperty("refinery.artifacts"));
    static final ObjectMapper json = new ObjectMapper();
    static final Map<Class<?>, Object> doubles = new LinkedHashMap<>();
    static final Set<String> controllers = new TreeSet<>();
    static final Set<String> expectedRoutes = new TreeSet<>();
    static ConfigurableApplicationContext context;
    static JsonNode docs;
    static JsonNode baseline;

    // Deliberately no application component scan: no DB, repositories, service
    // implementations, DataLoader, authentication handlers or MVC overrides.
    @Configuration(proxyBeanMethods = false)
    @EnableAutoConfiguration(excludeName = {
        "org.springframework.boot.autoconfigure.jdbc.DataSourceAutoConfiguration",
        "org.springframework.boot.autoconfigure.jdbc.DataSourceTransactionManagerAutoConfiguration",
        "org.springframework.boot.autoconfigure.jdbc.JdbcTemplateAutoConfiguration",
        "org.springframework.boot.autoconfigure.orm.jpa.HibernateJpaAutoConfiguration",
        "org.springframework.boot.autoconfigure.data.jpa.JpaRepositoriesAutoConfiguration"
    })
    static class DocumentationApplication {}

    @RestController
    static class OutsideController {
        @GetMapping("/refinery-outside-package")
        public String outside() { return "not part of the application package"; }
    }

    @BeforeAll
    static void startActualControllerContextAndFetchDocumentation() throws Exception {
        assertTrue(Set.of("flight", "newbee").contains(project));
        assertEquals(21, Runtime.version().feature());
        Files.createDirectories(artifacts);
        baseline = json.readTree(artifacts.resolve("baseline.json").toFile());
        assertEquals(project, baseline.path("project").asText());
        Properties springdoc = new Properties();
        try (var stream = RealDocumentationTest.class.getClassLoader().getResourceAsStream(
                "META-INF/maven/org.springdoc/springdoc-openapi-starter-common/pom.properties")) {
            assertNotNull(stream, "The migrated project's Springdoc starter must be present");
            springdoc.load(stream);
        }
        write("runtime.json", Map.of("javaVersion", System.getProperty("java.version"),
                "javaHome", System.getProperty("java.home"),
                "springBootVersion", SpringBootVersion.getVersion(),
                "springdocVersion", springdoc.getProperty("version")));
        assertTrue(SpringBootVersion.getVersion().startsWith("3.5."));
        assertTrue(springdoc.getProperty("version").startsWith("2.8."));

        var scanner = new ClassPathScanningCandidateComponentProvider(false);
        scanner.addIncludeFilter(new AnnotationTypeFilter(RestController.class));
        List<Class<?>> sources = new ArrayList<>();
        sources.add(DocumentationApplication.class);
        sources.add(OutsideController.class);
        sources.add(Class.forName(mall ? rootPackage + ".config.Swagger3Config"
                : rootPackage + ".SwaggerConfig"));
        for (var definition : scanner.findCandidateComponents(controllerPackage)) {
            Class<?> controller = Class.forName(definition.getBeanClassName());
            controllers.add(controller.getName());
            sources.add(controller);
        }
        write("controllers.json", controllers);
        Set<String> originalControllers = new TreeSet<>();
        baseline.path("controllers").forEach(value -> originalControllers.add(value.asText()));
        assertEquals(originalControllers, controllers, "All pinned original controllers must remain present");

        Map<Class<?>, Set<String>> collaborators = new LinkedHashMap<>();
        for (Class<?> source : sources) {
            if (!controllers.contains(source.getName())) continue;
            for (Class<?> type = source; type != Object.class; type = type.getSuperclass()) {
                for (Field field : type.getDeclaredFields()) {
                    if (injected(field.getAnnotations()) && field.getType().getName().startsWith(rootPackage)) {
                        collaborators.computeIfAbsent(field.getType(), ignored -> new LinkedHashSet<>())
                                .add(field.getName());
                    }
                }
            }
            for (Constructor<?> constructor : source.getDeclaredConstructors()) {
                if (injected(constructor.getAnnotations()) || source.getDeclaredConstructors().length == 1) {
                    for (Class<?> type : constructor.getParameterTypes()) {
                        if (type.getName().startsWith(rootPackage)) {
                            collaborators.computeIfAbsent(type, ignored -> new LinkedHashSet<>());
                        }
                    }
                }
            }
        }
        Map<String, Set<String>> recordedCollaborators = new LinkedHashMap<>();
        collaborators.forEach((type, aliases) -> recordedCollaborators.put(type.getName(), aliases));
        write("mocked-collaborators.json", recordedCollaborators);
        context = new SpringApplicationBuilder(sources.toArray(Class<?>[]::new))
                .initializers(application -> {
                    DefaultListableBeanFactory factory = (DefaultListableBeanFactory) application.getBeanFactory();
                    collaborators.forEach((type, aliases) -> {
                        Object instance = mock(type);
                        doubles.put(type, instance);
                        String name = Introspector.decapitalize(type.getSimpleName());
                        // MVC inspects Converter bean definitions for generic
                        // type metadata; a manually registered singleton alone
                        // has no definition. Keep the supplied double and expose
                        // its actual declared type without constructing services.
                        factory.registerBeanDefinition(name, new RootBeanDefinition(type));
                        factory.registerSingleton(name, instance);
                        aliases.stream().filter(alias -> !alias.equals(name))
                                .forEach(alias -> factory.registerAlias(name, alias));
                    });
                })
                .run("--server.port=0", "--spring.main.banner-mode=off",
                        "--spring.config.location=optional:file:" + artifacts.resolve("empty-config") + "/");

        // Legacy MyBatis jars are not Boot 3 auto-configuration candidates, so
        // naming them in excludeName is invalid. With no DataSource and no
        // application scan, neither legacy nor current MyBatis starts a database.
        assertTrue(context.getBeansOfType(javax.sql.DataSource.class).isEmpty());
        var mappings = context.getBean("requestMappingHandlerMapping", RequestMappingHandlerMapping.class);
        List<Map<String, Object>> inventory = new ArrayList<>();
        boolean outsideRegistered = false;
        for (var entry : mappings.getHandlerMethods().entrySet()) {
            var mapping = entry.getKey();
            var handler = entry.getValue();
            if (mapping.getPatternValues().contains("/refinery-outside-package")) outsideRegistered = true;
            if (!controllers.contains(handler.getBeanType().getName())) continue;
            Set<RequestMethod> methods = mapping.getMethodsCondition().getMethods();
            assertFalse(methods.isEmpty(), "Unexpected unconstrained HTTP method requires explicit review");
            for (String path : mapping.getPatternValues()) {
                for (RequestMethod method : methods) expectedRoutes.add(method.name() + " " + path);
            }
            inventory.add(Map.of("controller", handler.getBeanType().getName(),
                    "method", handler.getMethod().getName(), "paths", mapping.getPatternValues(),
                    "httpMethods", methods.stream().map(Enum::name).sorted().toList()));
        }
        write("registered-routes.json", inventory);
        assertTrue(outsideRegistered);
        int port = ((ServletWebServerApplicationContext) context).getWebServer().getPort();
        try (HttpClient client = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(15)).build()) {
            var response = client.send(HttpRequest.newBuilder(URI.create(
                    "http://localhost:" + port + "/v3/api-docs"))
                    .timeout(Duration.ofSeconds(90)).GET().build(), HttpResponse.BodyHandlers.ofString());
            Files.writeString(artifacts.resolve("api-docs.json"), response.body());
            assertEquals(200, response.statusCode());
            docs = json.readTree(response.body());
            assertTrue(docs.path("openapi").asText().startsWith("3."));
        }
    }

    @AfterAll
    static void stopContext() { if (context != null) context.close(); }

    @Test
    void preservesOriginalMetadata() {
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
    void documentsEveryActualRouteAndExcludesOutsidePackage() throws Exception {
        Set<String> actual = new TreeSet<>();
        docs.path("paths").fields().forEachRemaining(path -> path.getValue().fieldNames().forEachRemaining(method -> {
            if (Set.of("get", "post", "put", "delete", "patch", "head", "options", "trace").contains(method)) {
                actual.add(method.toUpperCase(java.util.Locale.ROOT) + " " + path.getKey());
            }
        }));
        write("documented-routes.json", actual);
        Set<String> originalRoutes = new TreeSet<>();
        baseline.path("routes").forEach(value -> originalRoutes.add(value.asText()));
        assertFalse(originalRoutes.isEmpty());
        assertEquals(originalRoutes, expectedRoutes, "Every pinned original route must survive migration");
        assertEquals(originalRoutes, actual, "Default docs must exactly match the pinned original routes");
        if (!mall) {
            assertEquals(Set.of("GET /airports", "GET /airports/{iata-code}", "GET /flights",
                    "GET /flights/{flight-id}", "GET /passengers", "GET /passengers/{passenger-id}",
                    "GET /bookings", "GET /bookings/{bookingId}"), actual);
        } else {
            assertTrue(actual.containsAll(Set.of("GET /api/v1/search", "GET /api/v1/goods/detail/{goodsId}",
                    "GET /manage-api/v1/adminUser/profile", "POST /manage-api/v1/adminUser/login")));
        }
    }

    @Test
    void preservesRealAnnotationsAndResponseSchemas() {
        if (mall) {
            JsonNode search = operation("/api/v1/search", "get");
            assertEquals("商品搜索接口", search.path("summary").asText());
            assertEquals("根据关键字和分类id进行搜索", search.path("description").asText());
            assertTrue(search.path("tags").toString().contains("4.新蜂商城商品相关接口"));
            assertEquals("搜索关键字", parameter(search, "keyword").path("description").asText());
            JsonNode detail = operation("/api/v1/goods/detail/{goodsId}", "get");
            assertEquals("商品详情接口", detail.path("summary").asText());
            assertEquals("传参为商品id", detail.path("description").asText());
            assertEquals("商品id", parameter(detail, "goodsId").path("description").asText());
            JsonNode properties = docs.path("components").path("schemas")
                    .path("NewBeeMallGoodsDetailVO").path("properties");
            assertEquals("商品名称", properties.path("goodsName").path("description").asText());
            assertEquals("商品详情字段", properties.path("goodsDetailContent").path("description").asText());
            // These are the two original ApiParam + Spring RequestBody sites.
            // The descriptions belong to each operation's requestBody, not the
            // shared component schemas used by other operations.
            JsonNode updateBody = operation("/api/v1/user/info", "put").path("requestBody");
            assertEquals("用户信息", updateBody.path("description").asText());
            assertFalse(updateBody.path("content").isEmpty());
            JsonNode orderBody = operation("/api/v1/saveOrder", "post").path("requestBody");
            assertEquals("订单参数", orderBody.path("description").asText());
            assertFalse(orderBody.path("content").isEmpty());
            JsonNode userSchema = docs.path("components").path("schemas").path("MallUserUpdateParam");
            assertEquals("用户昵称", userSchema.path("properties").path("nickName").path("description").asText());
            assertFalse(userSchema.hasNonNull("description"), "Operation metadata leaked into MallUserUpdateParam");
            JsonNode orderSchema = docs.path("components").path("schemas").path("SaveOrderParam");
            assertEquals("订单项id数组", orderSchema.path("properties").path("cartItemIds").path("description").asText());
            assertFalse(orderSchema.hasNonNull("description"), "Operation metadata leaked into SaveOrderParam");
        } else {
            JsonNode booking = docs.path("components").path("schemas").path("FlightBookingModel");
            assertTrue(booking.path("properties").has("id"));
            assertTrue(booking.path("properties").has("passenger"));
            assertTrue(booking.path("properties").has("flights"));
            assertEquals("path", parameter(operation("/flights/{flight-id}", "get"), "flight-id").path("in").asText());
            assertTrue(parameter(operation("/bookings", "get"), "uid").has("required"));
            assertFalse(parameter(operation("/bookings", "get"), "uid").path("required").asBoolean());
        }
    }

    @Test
    void preservesGlobalTokenAndIgnoredAuthenticationArguments() {
        for (JsonNode path : docs.path("paths")) {
            for (JsonNode operation : path) {
                if (!operation.has("responses")) continue;
                if (mall) {
                    JsonNode token = parameter(operation, "token");
                    assertEquals("header", token.path("in").asText());
                    assertTrue(token.has("required"));
                    assertFalse(token.path("required").asBoolean());
                    assertEquals("string", token.path("schema").path("type").asText());
                    assertEquals("登录认证token", token.path("description").asText());
                } else {
                    for (JsonNode parameter : operation.path("parameters")) assertNotEquals("token", parameter.path("name").asText());
                }
            }
        }
        if (mall) {
            JsonNode search = operation("/api/v1/search", "get");
            assertEquals(Set.of("keyword", "goodsCategoryId", "orderBy", "pageNumber", "token"), parameterNames(search));
            JsonNode profile = operation("/manage-api/v1/adminUser/profile", "get");
            assertEquals(Set.of("token"), parameterNames(profile));
            assertFalse(search.has("requestBody"));
            assertFalse(profile.has("requestBody"));
            assertFalse(docs.path("components").path("schemas").has("MallUser"));
            assertFalse(docs.path("components").path("schemas").has("AdminUserToken"));
        }
    }

    @Test
    void generatesDocumentationWithoutExecutingBusinessCollaborators() {
        assertFalse(doubles.isEmpty(), "The isolated MVC context must record its service doubles");
        doubles.values().forEach(instance -> verifyNoInteractions(instance));
    }

    static boolean injected(Annotation[] annotations) {
        for (Annotation annotation : annotations) {
            if (Set.of("Autowired", "Resource", "Inject").contains(annotation.annotationType().getSimpleName())) return true;
        }
        return false;
    }

    static JsonNode operation(String path, String method) {
        JsonNode result = docs.path("paths").path(path).path(method);
        assertFalse(result.isMissingNode(), method + " " + path);
        return result;
    }

    static Set<String> parameterNames(JsonNode operation) {
        Set<String> names = new TreeSet<>();
        operation.path("parameters").forEach(parameter -> names.add(parameter.path("name").asText()));
        return names;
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

    static void write(String name, Object value) throws Exception {
        Files.writeString(artifacts.resolve(name), json.writerWithDefaultPrettyPrinter().writeValueAsString(value));
    }
}
