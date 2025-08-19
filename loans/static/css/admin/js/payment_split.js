document.addEventListener("DOMContentLoaded", function () {
    const loanSelect = document.querySelector("#id_loans");

    // Ensure only one loan can be selected
    loanSelect.addEventListener("change", function () {
        for (let option of loanSelect.options) {
            if (option !== loanSelect.selectedOptions[0]) {
                option.selected = false;
            }
        }
    });
});
