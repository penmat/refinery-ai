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
import java.util.ArrayList;
import java.util.List;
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
import org.springframework.web.servlet.mvc.method.annotation.RequestMappingHandlerMapping;
import static org.junit.jupiter.api.Assertions.*;

/** Actual application and services; only DataSource is replaced by a never-connect implementation. */
class NewbeeMallStartupTest {
    static final Path output = Path.of(System.getProperty("refinery.artifacts"));
    static final ObjectMapper json = new ObjectMapper();
    static final AtomicInteger connectionAttempts = new AtomicInteger();
    static ConfigurableApplicationContext context;
    static JsonNode baseline;

    static class NeverConnectDataSource extends AbstractDataSource {
        @Override public Connection getConnection() {
            connectionAttempts.incrementAndGet();
            throw new AssertionError("Probe must never open a database connection");
        }
        @Override public Connection getConnection(String user, String password) { return getConnection(); }
    }
    @Configuration(proxyBeanMethods = false)
    static class NoDatabaseConfiguration {
        @Bean DataSource dataSource() { return new NeverConnectDataSource(); }
    }
    @BeforeAll static void start() throws Exception {
        assertEquals(21, Runtime.version().feature());
        Files.createDirectories(output);
        baseline=json.readTree(output.resolve("baseline.json").toFile());
        write("runtime.json", Map.of("javaVersion",System.getProperty("java.version"),
            "javaHome",System.getProperty("java.home"),"springBootVersion",SpringBootVersion.getVersion(),
            "mybatisStarterVersion",version("org.mybatis.spring.boot","mybatis-spring-boot-autoconfigure"),
            "mybatisSpringVersion",version("org.mybatis","mybatis-spring")));
        context=new SpringApplicationBuilder(Class.forName("ltd.newbee.mall.NewBeeMallApplication"),NoDatabaseConfiguration.class)
            .run("--server.port=0","--spring.main.banner-mode=off",
                "--spring.config.location=optional:file:"+output.resolve("empty-config")+"/",
                "--spring.sql.init.mode=never","--mybatis.mapper-locations=classpath:mapper/*Mapper.xml");
    }
    @AfterAll static void stop() throws Exception {
        if(context!=null)context.close();
        write("database-isolation.json",Map.of("connectionAttempts",connectionAttempts.get(),
            "realDatabaseConfigured",false,"serviceMocks",0));
    }
    @Test void registersAllActualMappersServicesAndControllers() throws Exception {
        var factory=context.getBean(SqlSessionFactory.class);
        assertInstanceOf(NeverConnectDataSource.class,context.getBean(DataSource.class));
        assertSame(context.getBean(DataSource.class),factory.getConfiguration().getEnvironment().getDataSource());
        Set<String> mappers=new TreeSet<>();
        factory.getConfiguration().getMapperRegistry().getMappers().forEach(type->{
            mappers.add(type.getName());assertNotNull(context.getBean(type));
        });
        assertEquals(expected("mappers"),mappers);assertEquals(9,mappers.size());
        for(String id:expected("mappedStatements"))assertTrue(factory.getConfiguration().hasStatement(id),id);
        for(String name:expected("services")) {
            Object bean=context.getBean(Class.forName(name));
            assertFalse(org.mockito.Mockito.mockingDetails(bean).isMock(),name);
        }
        assertEquals(8,expected("services").size());
        for(String name:expected("controllers"))assertNotNull(context.getBean(Class.forName(name)));
        write("components.json",Map.of("mappers",mappers,"services",expected("services"),
            "controllers",expected("controllers"),"mappedStatements",expected("mappedStatements")));
        List<Map<String,Object>> routes=new ArrayList<>();
        context.getBean(RequestMappingHandlerMapping.class).getHandlerMethods().forEach((info,handler)->{
            if(handler.getBeanType().getName().startsWith("ltd.newbee.mall."))routes.add(Map.of(
                "controller",handler.getBeanType().getName(),"paths",info.getPatternValues(),
                "methods",info.getMethodsCondition().getMethods().stream().map(Enum::name).toList()));
        });
        assertFalse(routes.isEmpty());write("registered-routes.json",routes);
        assertEquals(0,connectionAttempts.get());
    }
    @Test void rendersAnonymousLoginAndRegistrationPages() throws Exception {
        Map<String,String> pages=Map.of("/login","NewBee商城-登录","/register","NewBee商城-注册",
            "/admin/login","newbee-mall管理系统 | Log in");
        List<Map<String,Object>> responses=new ArrayList<>();
        try(HttpClient client=HttpClient.newBuilder().followRedirects(HttpClient.Redirect.NEVER).build()) {
            for(var page:pages.entrySet()) {
                var response=get(client,page.getKey());
                Files.writeString(output.resolve(page.getKey().substring(1).replace('/','-')+".html"),response.body());
                assertEquals(200,response.statusCode(),page.getKey());
                assertTrue(response.body().contains("<title>"+page.getValue()+"</title>"),page.getKey());
                assertTrue(response.body().contains("<form"),page.getKey());
                responses.add(Map.of("path",page.getKey(),"status",response.statusCode(),"expectedTitle",page.getValue()));
            }
        }
        write("public-pages.json",responses);assertEquals(0,connectionAttempts.get());
    }
    @Test void redirectsAnonymousProtectedMallAndAdminRoutes() throws Exception {
        Map<String,String> paths=Map.of("/shop-cart","/login","/orders","/login",
            "/admin/index","/admin/login","/admin/goods","/admin/login");
        List<Map<String,Object>> responses=new ArrayList<>();
        try(HttpClient client=HttpClient.newBuilder().followRedirects(HttpClient.Redirect.NEVER).build()) {
            for(var path:paths.entrySet()) {
                var response=get(client,path.getKey());
                assertEquals(302,response.statusCode(),path.getKey());
                String location=response.headers().firstValue("location").orElseThrow();
                assertEquals(path.getValue(),URI.create(location).getPath(),path.getKey());
                responses.add(Map.of("path",path.getKey(),"status",response.statusCode(),"location",location));
            }
        }
        write("anonymous-redirects.json",responses);assertEquals(0,connectionAttempts.get());
    }
    static HttpResponse<String> get(HttpClient client,String path) throws Exception {
        int port=((ServletWebServerApplicationContext)context).getWebServer().getPort();
        return client.send(HttpRequest.newBuilder(URI.create("http://localhost:"+port+path)).GET().build(),
            HttpResponse.BodyHandlers.ofString());
    }
    static Set<String> expected(String key) {
        Set<String> result=new TreeSet<>();baseline.path(key).forEach(v->result.add(v.asText()));return result;
    }
    static String version(String group,String artifact) throws Exception {
        Properties properties=new Properties();
        try(var stream=NewbeeMallStartupTest.class.getClassLoader().getResourceAsStream(
            "META-INF/maven/"+group+"/"+artifact+"/pom.properties")) {
            assertNotNull(stream);properties.load(stream);
        }
        return properties.getProperty("version");
    }
    static void write(String file,Object value) throws Exception {
        Files.writeString(output.resolve(file),json.writerWithDefaultPrettyPrinter().writeValueAsString(value));
    }
}
