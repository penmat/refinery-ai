package im.zhaojun.zfile.config;

import cn.dev33.satoken.interceptor.SaInterceptor;
import cn.dev33.satoken.router.SaRouter;
import cn.dev33.satoken.stp.StpUtil;
import cn.dev33.satoken.strategy.SaFirewallStrategy;
import cn.dev33.satoken.strategy.hooks.SaFirewallCheckHook;
import cn.dev33.satoken.strategy.hooks.SaFirewallCheckHookForHttpMethod;
import im.zhaojun.zfile.model.constant.ZFileConstant;
import jakarta.annotation.PostConstruct;
import jakarta.annotation.PreDestroy;
import org.springframework.context.annotation.Configuration;
import org.springframework.web.servlet.config.annotation.InterceptorRegistry;
import org.springframework.web.servlet.config.annotation.WebMvcConfigurer;
import org.springframework.web.servlet.resource.ResourceHttpRequestHandler;

import java.util.List;
import java.util.Objects;
import java.util.Set;

@Configuration
public class SaTokenConfigure implements WebMvcConfigurer {

    private static final Set<String> WEB_DAV_METHODS = Set.of("PROPFIND", "PROPPATCH", "REPORT");
    private final SaFirewallCheckHook defaultMethodPolicy = SaFirewallCheckHookForHttpMethod.instance;
    private final SaFirewallCheckHook webDavMethodPolicy = (request, response, argument) -> {
        String path = request.getRequestPath();
        String prefix = ZFileConstant.WEB_DAV_PREFIX;
        if (WEB_DAV_METHODS.contains(request.getMethod())
                && (path.equals(prefix) || path.startsWith(prefix + "/"))) {
            return;
        }
        defaultMethodPolicy.execute(request, response, argument);
    };

    @PostConstruct
    public void registerWebDavMethods() {
        List<SaFirewallCheckHook> hooks = SaFirewallStrategy.instance.checkHooks;
        int index = hooks.indexOf(defaultMethodPolicy);
        if (index >= 0) {
            hooks.set(index, webDavMethodPolicy);
        }
    }

    @PreDestroy
    public void restoreDefaultMethodPolicy() {
        List<SaFirewallCheckHook> hooks = SaFirewallStrategy.instance.checkHooks;
        int index = hooks.indexOf(webDavMethodPolicy);
        if (index >= 0) {
            hooks.set(index, defaultMethodPolicy);
        }
    }

    @Override
    public void addInterceptors(InterceptorRegistry registry) {
        registry.addInterceptor(new SaInterceptor(handler -> {
            SaRouter.match("/admin/**", "/admin", () -> {
                // 如果不是静态页面, 则校验是否登录
                if (!Objects.equals(handler.getClass(), ResourceHttpRequestHandler.class)) {
                    StpUtil.checkLogin();
                }
            });
        })).addPathPatterns("/**");
    }

}