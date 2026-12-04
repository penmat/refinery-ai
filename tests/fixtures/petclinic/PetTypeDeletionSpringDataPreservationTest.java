package org.springframework.samples.petclinic.service.clinicService;
import jakarta.persistence.EntityManager;
import jakarta.persistence.PersistenceContext;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.samples.petclinic.model.Vet;
import org.springframework.samples.petclinic.service.ClinicService;
import org.springframework.test.context.ActiveProfiles;
import org.springframework.transaction.annotation.Transactional;
import static org.junit.jupiter.api.Assertions.*;
@SpringBootTest
@ActiveProfiles({"spring-data-jpa", "hsqldb"})
class PetTypeDeletionSpringDataPreservationTest {
 @PersistenceContext EntityManager em;
 @Autowired ClinicService clinicService;
 @Test @Transactional void deletionKeepsUnrelatedManagedChanges() {
  Vet unrelated = clinicService.findVetById(1);
  clinicService.deletePetType(clinicService.findPetTypeById(1));
  assertTrue(em.contains(unrelated), "Pet-type deletion detached an unrelated veterinarian");
  unrelated.setFirstName("Preserved");
  em.flush();
  em.detach(unrelated);
  assertEquals("Preserved", clinicService.findVetById(1).getFirstName());
  assertNull(clinicService.findPetTypeById(1));
 }
 @Test @Transactional void detachedInputEvictsOnlyDeletedType() {
  Vet unrelated = clinicService.findVetById(1);
  org.springframework.samples.petclinic.model.PetType detached = clinicService.findPetTypeById(1);
  em.detach(detached);
  clinicService.findPetTypeById(1); // Re-load a distinct managed instance of the same row.
  clinicService.deletePetType(detached);
  assertTrue(em.contains(unrelated));
  assertNull(clinicService.findPetTypeById(1));
 }
}
