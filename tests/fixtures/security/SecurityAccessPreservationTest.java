package online.patologia.shop;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.test.context.junit4.SpringRunner;
import org.springframework.test.web.servlet.MockMvc;
import static org.springframework.security.test.web.servlet.request.SecurityMockMvcRequestPostProcessors.user;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.security.test.web.servlet.response.SecurityMockMvcResultMatchers.authenticated;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.content;
import static org.hamcrest.Matchers.containsString;
import static org.hamcrest.Matchers.not;

@RunWith(SpringRunner.class)
@SpringBootTest
@AutoConfigureMockMvc
public class SecurityAccessPreservationTest {
 @Autowired MockMvc mvc;
 @Test public void anonymousLoginPageRemainsPublic() throws Exception { mvc.perform(get("/login.html")).andExpect(status().isOk()); }
 @Test public void anonymousLoginErrorRemainsPublic() throws Exception { mvc.perform(get("/login-error.html")).andExpect(status().isOk()); }
 @Test public void anonymousRegistrationRemainsPublic() throws Exception { mvc.perform(get("/user/new")).andExpect(status().isOk()); }
 @Test public void adminPanelRemainsProtected() throws Exception { mvc.perform(get("/panel")).andExpect(status().is3xxRedirection()); }
 @Test public void userCannotReadAdminPanel() throws Exception { mvc.perform(get("/panel").with(user("customer").roles("USER"))).andExpect(status().isForbidden()); }
 @Test public void userCannotCreateProduct() throws Exception { mvc.perform(get("/product/new").with(user("customer").roles("USER"))).andExpect(status().isForbidden()); }
 @Test public void knownUserCanStillAuthenticate() throws Exception { mvc.perform(post("/login.html").param("username", "mroz").param("password", "mroz")).andExpect(authenticated().withUsername("mroz")); }
 @Test public void userDoesNotSeeAdminControls() throws Exception { mvc.perform(get("/").with(user("customer").roles("USER"))).andExpect(status().isOk()).andExpect(content().string(not(containsString("Panel admina")))); }
 @Test public void adminStillSeesAdminControls() throws Exception { mvc.perform(get("/").with(user("admin").roles("ADMIN"))).andExpect(status().isOk()).andExpect(content().string(containsString("Panel admina"))); }
}
