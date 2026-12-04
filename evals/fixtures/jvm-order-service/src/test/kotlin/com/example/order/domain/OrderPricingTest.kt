package com.example.order.domain

import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertThrows
import org.junit.jupiter.api.Test

class OrderPricingTest {
    @Test
    fun `applyBasisPoints uses banker rounding on exact half cents`() {
        // 100 cents * 250 bps (2.5%) = 2.5 -> HALF_EVEN rounds to 2
        assertEquals(2L, OrderPricing.applyBasisPoints(100L, 250))
        // 300 cents * 250 bps (2.5%) = 7.5 -> HALF_EVEN rounds to 8
        assertEquals(8L, OrderPricing.applyBasisPoints(300L, 250))
    }

    @Test
    fun `applyBasisPoints rejects negative inputs`() {
        assertThrows(IllegalArgumentException::class.java) { OrderPricing.applyBasisPoints(-1L, 100) }
        assertThrows(IllegalArgumentException::class.java) { OrderPricing.applyBasisPoints(100L, -1) }
    }
}
