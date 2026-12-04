package org.springframework.samples.petclinic;

import jakarta.validation.Validation;
import org.junit.jupiter.api.Test;
import org.springframework.samples.petclinic.dto.PetTypeDto;
import org.springframework.samples.petclinic.dto.UserDto;
import static org.junit.jupiter.api.Assertions.*;

class GeneratedDtoValidationPreservationTest {
    @Test void petTypeIdRetainsOriginalNotNullValidation() {
        try (var factory = Validation.buildDefaultValidatorFactory()) {
            var errors = factory.getValidator().validate(new PetTypeDto());
            assertEquals(1, errors.size());
            assertEquals("id", errors.iterator().next().getPropertyPath().toString());
        }
    }
    @Test void petTypeNameRemainsOptional() {
        try (var factory = Validation.buildDefaultValidatorFactory()) {
            assertTrue(factory.getValidator().validate(new PetTypeDto().id(1)).isEmpty());
        }
    }
    @Test void userPasswordRemainsOptionalAtDtoValidationBoundary() {
        try (var factory = Validation.buildDefaultValidatorFactory()) {
            assertTrue(factory.getValidator().validate(new UserDto().username("username")).isEmpty());
        }
    }
}
