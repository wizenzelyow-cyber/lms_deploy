document.addEventListener('DOMContentLoaded', function () {
    const amount = document.getElementById('id_amount');
    const interest = document.getElementById('id_interest_rate');
    const serviceFee = document.getElementById('id_service_fee');
    const loanTerm = document.getElementById('id_loan_term');

    function removeCommas(str) {
        return parseFloat(str.replace(/,/g, '')) || 0;
    }

    function calculate() {
        const amt = removeCommas(amount.value);
        const int = parseFloat(interest.value) || 0;
        const fee = parseFloat(serviceFee.value) || 0;
        const term = parseInt(loanTerm.value) || 0;

        if (amt && int >= 0 && fee >= 0) {
            const interestAmt = amt * (int / 100);
            const serviceFeeAmt = amt * (fee / 100);
            const net = amt - interestAmt - serviceFeeAmt;

            const totalPayable = amt + interestAmt;
            const monthly = term > 0 ? totalPayable / term : 0;

            document.querySelector('[id$="net_amount_display"]').textContent =
                net.toLocaleString('en-US', { minimumFractionDigits: 2 });
            document.querySelector('[id$="monthly_amortization_display"]').textContent =
                monthly.toLocaleString('en-US', { minimumFractionDigits: 2 });
        }
    }

    [amount, interest, serviceFee, loanTerm].forEach(input => {
        if (input) input.addEventListener('input', calculate);
    });

    calculate(); // Initial call
});
