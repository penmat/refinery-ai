package ltd.newbee.mall.api;

import io.swagger.annotations.*;
import ltd.newbee.mall.entity.MallUser;
import ltd.newbee.mall.entity.AdminUserToken;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

@RestController
@Api(value = "商城", tags = "新蜂商城 \"接口\"")
public class MallController {
    @GetMapping("/api/v1/goods")
    @ApiOperation(value = "商品查询", notes = "登录后查询\n保留 \"引号\" 和 \\ 路径")
    public GoodsResponse goods(MallUser mallUser, @ApiParam("搜索关键字") @RequestParam String keyword) {
        return new GoodsResponse();
    }

    @GetMapping("/api/v1/admin")
    @ApiOperation(value = "管理查询", notes = "忽略登录对象")
    public GoodsResponse admin(AdminUserToken adminUserToken) { return new GoodsResponse(); }

    @PostMapping("/api/v1/users")
    public GoodsResponse user(@ApiParam("用户信息") @RequestBody Body body, MallUser ignored) {
        return new GoodsResponse();
    }

    @PostMapping("/api/v1/orders")
    public GoodsResponse order(@RequestBody @ApiParam("订单参数") Body body, AdminUserToken ignored) {
        return new GoodsResponse();
    }

    public static class Body {
        public String value;
    }

    public static class GoodsResponse {
        @ApiModelProperty("商品名称 \"中文\"\\suffix")
        public String goodsName;
    }
}
