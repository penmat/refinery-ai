package com.dxbair.services.flightbooking;

import io.swagger.annotations.Api;
import io.swagger.annotations.ApiOperation;
import io.swagger.annotations.ApiParam;
import io.swagger.annotations.ApiModelProperty;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

@RestController
@Api(value = "Fallback flights", tags = {"航班 \"查询\"", "Booking"})
public class FlightController {
    @GetMapping("/api/flights")
    @ApiOperation(value = "查询航班", notes = "Notes: \"quoted\"\n路径 C:\\flights; \u822a\u73ed")
    public FlightResponse flights(@ApiParam(value = "目的地 \"机场\"") @RequestParam String destination) {
        return new FlightResponse();
    }

    @GetMapping("/internal/status")
    public String status() { return "ok"; }

    public static class FlightResponse {
        @ApiModelProperty("航班号 \"编号\"\\suffix")
        public String flightNumber;
    }
}
