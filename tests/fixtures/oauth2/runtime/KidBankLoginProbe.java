package refinery.probe;

import com.learnwithted.kidbank.KidBankApplication;
import com.learnwithted.kidbank.domain.UserProfile;
import com.learnwithted.kidbank.domain.UserProfileRepository;
import com.learnwithted.kidbank.domain.Role;
import com.learnwithted.kidbank.domain.PhoneNumber;
import java.util.Map;
import org.springframework.boot.builder.SpringApplicationBuilder;
import org.springframework.boot.web.servlet.context.ServletWebServerApplicationContext;
import org.springframework.security.core.Authentication;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.security.web.csrf.CsrfToken;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;

@RestController
public class KidBankLoginProbe {
    @GetMapping("/refinery/session")
    public Map<String, String> session(@AuthenticationPrincipal UserProfile profile,
            Authentication auth, CsrfToken csrf) {
        if (profile != auth.getPrincipal()) throw new IllegalStateException("Domain principal changed");
        return Map.of("profile", profile.name(), "role", profile.role().name(), "authorities",
                auth.getAuthorities().toString(), "csrf", csrf.getToken());
    }

    public static void main(String[] args) {
        var context = new SpringApplicationBuilder(KidBankApplication.class, KidBankLoginProbe.class).run(args);
        var profiles = context.getBean(UserProfileRepository.class);
        var parent = profiles.save(new UserProfile("Test Parent", new PhoneNumber("+12025550101"),
                "parent@example.invalid", Role.PARENT));
        var kid = profiles.save(new UserProfile("Test Kid", new PhoneNumber("+12025550102"),
                "kid@example.invalid", Role.KID));
        if (parent.getId() == null || kid.getId() == null || parent.getId().equals(kid.getId())
                || !profiles.findById(parent.getId()).isPresent()
                || !profiles.findById(kid.getId()).isPresent()) {
            throw new IllegalStateException("Repository did not persist two distinct generated identifiers");
        }
        System.out.println("REFINERY_GENERATED_IDS=" + parent.getId() + "," + kid.getId());
        System.out.println("REFINERY_PORT=" + ((ServletWebServerApplicationContext) context).getWebServer().getPort());
    }
}
