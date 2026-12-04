package PACKAGE_NAME;

import AUTHORITIES_EXTRACTOR_IMPORT;
import PRINCIPAL_EXTRACTOR_IMPORT;
import java.util.Collection;
import java.util.LinkedHashMap;
import java.util.Map;
import jakarta.servlet.http.HttpServletRequest;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Bean;
import org.springframework.http.RequestEntity;
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import org.springframework.security.config.annotation.web.builders.HttpSecurity;
import org.springframework.security.config.oauth2.client.CommonOAuth2Provider;
import org.springframework.security.core.GrantedAuthority;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.security.oauth2.client.oidc.userinfo.OidcUserService;
import org.springframework.security.oauth2.client.registration.ClientRegistrationRepository;
import org.springframework.security.oauth2.client.registration.InMemoryClientRegistrationRepository;
import org.springframework.security.oauth2.client.userinfo.DefaultOAuth2UserService;
import org.springframework.security.oauth2.client.web.DefaultOAuth2AuthorizationRequestResolver;
import org.springframework.security.oauth2.client.web.OAuth2AuthorizationRequestResolver;
import org.springframework.security.oauth2.core.ClientAuthenticationMethod;
import org.springframework.security.oauth2.core.endpoint.OAuth2AuthorizationRequest;
import org.springframework.security.oauth2.core.oidc.user.DefaultOidcUser;
import org.springframework.security.oauth2.core.oidc.user.OidcUser;
import org.springframework.security.web.authentication.SavedRequestAwareAuthenticationSuccessHandler;
import org.springframework.security.web.context.HttpSessionSecurityContextRepository;
import org.springframework.web.util.UriComponentsBuilder;

public class MigratedGoogleUserInfoLogin {
    private final PRINCIPAL_EXTRACTOR principals;
    private final AUTHORITIES_EXTRACTOR authorities;

    MigratedGoogleUserInfoLogin(PRINCIPAL_EXTRACTOR principals, AUTHORITIES_EXTRACTOR authorities) {
        this.principals = principals;
        this.authorities = authorities;
    }

    private static final class DomainUser extends DefaultOidcUser {
        private final Object profile;

        DomainUser(OidcUser google, Object profile, Collection<? extends GrantedAuthority> roles) {
            super(roles, google.getIdToken(), google.getUserInfo());
            this.profile = java.util.Objects.requireNonNull(profile);
        }
    }

    @Bean
    ClientRegistrationRepository googleRegistration(
            @Value("${security.oauth2.client.client-id}") String id,
            @Value("${security.oauth2.client.client-secret}") String secret,
            @Value("${security.oauth2.client.user-authorization-uri}") String authorizationUri,
            @Value("${security.oauth2.client.access-token-uri}") String tokenUri,
            @Value("${security.oauth2.resource.user-info-uri}") String userInfoUri,
            @Value("${spring.security.oauth2.client.provider.google.jwk-set-uri:https://www.googleapis.com/oauth2/v3/certs}") String keys,
            @Value("${security.oauth2.client.scope}") String[] scopes) {
        var google = CommonOAuth2Provider.GOOGLE.getBuilder("google")
                .clientId(id).clientSecret(secret).clientAuthenticationMethod(ClientAuthenticationMethod.CLIENT_SECRET_POST)
                .authorizationUri(authorizationUri).tokenUri(tokenUri).userInfoUri(userInfoUri)
                .jwkSetUri(keys).userNameAttributeName("id").scope(scopes).redirectUri("{baseUrl}/login").build();
        return new InMemoryClientRegistrationRepository(google);
    }

    void configure(HttpSecurity http, ClientRegistrationRepository registrations) throws Exception {
        var authorization = new DefaultOAuth2AuthorizationRequestResolver(registrations, "/oauth2/authorization");
        var entry = new OAuth2AuthorizationRequestResolver() {
            public OAuth2AuthorizationRequest resolve(HttpServletRequest request) {
                if (request.getRequestURI().equals(request.getContextPath() + "/login")
                        && "GET".equals(request.getMethod()) && request.getParameter("code") == null
                        && request.getParameter("error") == null) {
                    return authorization.resolve(request, "google");
                }
                return authorization.resolve(request);
            }
            public OAuth2AuthorizationRequest resolve(HttpServletRequest request, String id) {
                return authorization.resolve(request, id);
            }
        };
        var userInfo = new DefaultOAuth2UserService();
        userInfo.setRequestEntityConverter(request -> RequestEntity.get(UriComponentsBuilder
                .fromUriString(request.getClientRegistration().getProviderDetails().getUserInfoEndpoint().getUri())
                .queryParam("oauth_token", "{token}").encode().buildAndExpand(request.getAccessToken().getTokenValue()).toUri()).build());
        userInfo.setAttributesConverter(request -> attributes -> {
            var claims = new LinkedHashMap<String, Object>(attributes);
            // Google's v2 user-info document names the account ID "id". The OIDC
            // service compares the subject with the independently signed ID token.
            claims.putIfAbsent("sub", claims.get("id"));
            return claims;
        });
        var oidc = new OidcUserService();
        oidc.setOauth2UserService(userInfo);
        var savedRequest = new SavedRequestAwareAuthenticationSuccessHandler();
        var sessions = new HttpSessionSecurityContextRepository();
        http.oauth2Login(login -> login.loginPage("/login")
                .authorizationEndpoint(endpoint -> endpoint.authorizationRequestResolver(entry))
                .redirectionEndpoint(endpoint -> endpoint.baseUri("/login"))
                .userInfoEndpoint(endpoint -> endpoint.oidcUserService(request -> {
                    OidcUser google = oidc.loadUser(request);
                    Map<String, Object> attributes = google.getUserInfo().getClaims();
                    return new DomainUser(google, principals.extractPrincipal(attributes),
                            authorities.extractAuthorities(attributes));
                }))
                .successHandler((request, response, authentication) -> {
                    var user = (DomainUser) authentication.getPrincipal();
                    Map<String, Object> attributes = user.getUserInfo().getClaims();
                    var domainAuthentication = UsernamePasswordAuthenticationToken.authenticated(
                            user.profile, null, user.getAuthorities());
                    domainAuthentication.setDetails(attributes);
                    var context = SecurityContextHolder.createEmptyContext();
                    context.setAuthentication(domainAuthentication);
                    SecurityContextHolder.setContext(context);
                    sessions.saveContext(context, request, response);
                    savedRequest.onAuthenticationSuccess(request, response, domainAuthentication);
                }));
    }
}
