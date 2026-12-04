package outside;

import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;

@RestController
public class OutsideController {
    @GetMapping("/api/outside")
    public String outside() { return "excluded by package"; }
}
