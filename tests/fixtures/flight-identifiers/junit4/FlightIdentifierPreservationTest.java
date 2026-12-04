package com.dxbair.services.flightbooking.test;

import com.dxbair.services.flightbooking.domain.entity.Flight;
import com.dxbair.services.flightbooking.domain.entity.FlightBooking;
import com.dxbair.services.flightbooking.domain.entity.Passenger;
import com.dxbair.services.flightbooking.domain.repo.FlightBookingRepository;
import com.dxbair.services.flightbooking.domain.repo.FlightRepository;
import com.dxbair.services.flightbooking.domain.repo.PassengerRepository;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.context.junit4.SpringRunner;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;

import java.time.LocalDateTime;
import java.util.Arrays;
import java.util.HashSet;
import java.util.Set;
import java.util.stream.Collectors;
import java.util.stream.IntStream;

import static org.assertj.core.api.Assertions.assertThat;

/** Frozen from upstream 70b0d9fee1e78a5df7bdebe388430756cfa1956f, not a migrated candidate. */
@RunWith(SpringRunner.class)
@SpringBootTest(properties = {
        "spring.datasource.url=jdbc:h2:mem:refinery-identifiers-${random.uuid};DB_CLOSE_DELAY=-1;DB_CLOSE_ON_EXIT=FALSE"
})
public class FlightIdentifierPreservationTest {
    @Autowired FlightRepository flights;
    @Autowired PassengerRepository passengers;
    @Autowired FlightBookingRepository bookings;
    @Autowired PlatformTransactionManager transactionManager;
    @Autowired JdbcTemplate jdbc;

    @Test
    public void customPrefixesRemainUniqueAndRelationsReloadAcrossTransactions() {
        // Upstream CSVs contain 19 flights and 20 passengers. createSampleBookings
        // makes one booking per passenger plus another at indexes 0,3,...,18: 27.
        assertThat(new HashSet<>(jdbc.queryForList("select id from flight", String.class)))
                .isEqualTo(ids("FL", 19));
        assertThat(new HashSet<>(jdbc.queryForList("select id from passenger", String.class)))
                .isEqualTo(ids("PS", 20));
        assertThat(new HashSet<>(jdbc.queryForList("select id from flight_booking", String.class)))
                .isEqualTo(ids("FB", 27));

        TransactionTemplate tx = new TransactionTemplate(transactionManager);
        String[] first = tx.execute(status -> createBooking("first", null));
        assertThat(first).containsExactly("FL-20", "PS-21", "FB-28");
        String[] second = tx.execute(status -> createBooking("second", first[0]));
        assertThat(second).containsExactly("FL-21", "PS-22", "FB-29");
        assertThat(new HashSet<>(Arrays.asList(first[0], first[1], first[2],
                second[0], second[1], second[2]))).hasSize(6);

        // A new transaction gets new managed objects: this cannot pass just by
        // reading the in-memory associations supplied to saveAndFlush above.
        tx.execute(status -> {
            FlightBooking one = bookings.findById(first[2]).get();
            FlightBooking two = bookings.findById(second[2]).get();
            assertThat(one.getPassenger().getId()).isEqualTo("PS-21");
            assertThat(one.getPassenger().getEmail()).isEqualTo("oracle-first@example.invalid");
            assertThat(two.getPassenger().getId()).isEqualTo("PS-22");
            assertThat(one.getFlights().stream().map(Flight::getId).collect(Collectors.toSet()))
                    .containsExactlyInAnyOrder("FL-20");
            assertThat(two.getFlights().stream().map(Flight::getId).collect(Collectors.toSet()))
                    .containsExactlyInAnyOrder("FL-20", "FL-21");
            assertThat(flights.findById(first[0]).get().getBookings().stream()
                    .map(FlightBooking::getId).collect(Collectors.toSet()))
                    .containsExactlyInAnyOrder("FB-28", "FB-29");
            assertThat(bookings.findByPassengerId("PS-21").stream()
                    .map(FlightBooking::getId).collect(Collectors.toSet()))
                    .containsExactlyInAnyOrder("FB-28");
            return null;
        });
        assertThat(new HashSet<>(jdbc.queryForList("select id from flight", String.class)))
                .isEqualTo(ids("FL", 21));
        assertThat(new HashSet<>(jdbc.queryForList("select id from passenger", String.class)))
                .isEqualTo(ids("PS", 22));
        assertThat(new HashSet<>(jdbc.queryForList("select id from flight_booking", String.class)))
                .isEqualTo(ids("FB", 29));
    }

    private String[] createBooking(String label, String existingFlight) {
        Flight flight = new Flight(null, "DXB", "HEL",
                LocalDateTime.of(2030, 1, 2, 10, 0), LocalDateTime.of(2030, 1, 2, 15, 0));
        flight = flights.saveAndFlush(flight);
        Passenger passenger = new Passenger(null, "Oracle", label,
                "oracle-" + label + "@example.invalid");
        passenger = passengers.saveAndFlush(passenger);
        Set<Flight> selected = new HashSet<>();
        selected.add(flight);
        if (existingFlight != null) selected.add(flights.findById(existingFlight).get());
        FlightBooking booking = new FlightBooking();
        booking.setPassenger(passenger);
        booking.setFlights(selected);
        booking = bookings.saveAndFlush(booking);
        return new String[] {flight.getId(), passenger.getId(), booking.getId()};
    }

    private static Set<String> ids(String prefix, int last) {
        return IntStream.rangeClosed(1, last).mapToObj(n -> prefix + "-" + n)
                .collect(Collectors.toSet());
    }
}
