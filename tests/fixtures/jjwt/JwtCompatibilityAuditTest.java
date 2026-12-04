package com.sopromadze.blogapi;

import com.sopromadze.blogapi.security.JwtTokenProvider;
import com.sopromadze.blogapi.security.UserPrincipal;
import org.junit.jupiter.api.Test;
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import org.springframework.test.util.ReflectionTestUtils;
import java.util.List;
import static org.junit.jupiter.api.Assertions.*;

class JwtCompatibilityAuditTest {
    private JwtTokenProvider provider(int lifetime, String secret) {
        var provider = new JwtTokenProvider();
        ReflectionTestUtils.setField(provider, "jwtSecret", secret);
        ReflectionTestUtils.setField(provider, "jwtExpirationInMs", lifetime);
        return provider;
    }

    private String issue(JwtTokenProvider provider) {
        var user = new UserPrincipal(42L, "Test", "User", "test", "test@example.invalid", "unused", List.of());
        return provider.generateToken(new UsernamePasswordAuthenticationToken(user, "unused", List.of()));
    }

    @Test void existingTokenProviderCanIssueAndReadToken() {
        var provider = provider(3600000, "secret");
        String token = issue(provider);
        assertTrue(provider.validateToken(token));
        assertEquals(42L, provider.getUserIdFromJWT(token));
    }

    @Test void rejectsTokenSignedWithDifferentSecret() {
        var provider = provider(3600000, "secret");
        assertFalse(provider.validateToken(issue(provider(3600000, "differentsecret"))));
    }

    @Test void rejectsExpiredToken() {
        var provider = provider(-10000, "secret");
        assertFalse(provider.validateToken(issue(provider)));
    }
}
