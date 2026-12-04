package com.example.order.domain

import java.math.BigDecimal
import java.math.RoundingMode

object OrderPricing {
    private val TEN_THOUSAND = BigDecimal(10_000)

    fun applyBasisPoints(amountCents: Long, basisPoints: Int): Long {
        require(amountCents >= 0L) { "amountCents must be non-negative: $amountCents" }
        require(basisPoints >= 0) { "basisPoints must be non-negative: $basisPoints" }
        return BigDecimal.valueOf(amountCents)
            .multiply(BigDecimal.valueOf(basisPoints.toLong()))
            .divide(TEN_THOUSAND, 0, RoundingMode.HALF_EVEN)
            .longValueExact()
    }
}
