"use strict";

(() => {
  function finiteNumber(value, name, minimum, maximum = Infinity, exclusiveMinimum = false) {
    if (typeof value !== "number" || !Number.isFinite(value) ||
        (exclusiveMinimum ? value <= minimum : value < minimum) || value > maximum) {
      const lower = exclusiveMinimum ? "greater than " + minimum : "at least " + minimum;
      throw new RangeError(name + " must be a finite number " + lower +
        (Number.isFinite(maximum) ? " and at most " + maximum : "") + ".");
    }
    return value;
  }

  function calculateLoan({principal, annualRate, months} = {}) {
    finiteNumber(principal, "Loan amount", 0, Infinity, true);
    finiteNumber(annualRate, "Annual nominal interest rate", 0, 100);
    finiteNumber(months, "Term in months", 1, 600);
    if (!Number.isInteger(months)) throw new RangeError("Term in months must be a whole number.");

    const monthlyRate = annualRate / 1200;
    // log1p/expm1 avoid cancellation for very small positive interest rates.
    const paymentFactor = monthlyRate === 0 ? 1 / months :
      monthlyRate / -Math.expm1(-months * Math.log1p(monthlyRate));
    const monthlyPayment = monthlyRate === 0 ? principal / months : principal * paymentFactor;
    const totalRepayment = monthlyRate === 0 ? principal : Math.max(principal, monthlyPayment * months);
    const totalInterest = Math.max(0, totalRepayment - principal);
    if (![monthlyPayment, totalRepayment, totalInterest].every(Number.isFinite)) {
      throw new RangeError("Loan amount is too large to calculate a finite estimate.");
    }
    return {principal, annualRate, months, monthlyPayment, totalInterest, totalRepayment};
  }

  function calculateBudget({takeHomeIncome, existingDebt, livingCosts} = {}, monthlyPayment) {
    finiteNumber(takeHomeIncome, "Monthly take-home income", 0, Infinity, true);
    finiteNumber(existingDebt, "Existing monthly debt payments", 0);
    finiteNumber(livingCosts, "Monthly living costs", 0);
    finiteNumber(monthlyPayment, "Estimated monthly loan payment", 0);
    const remaining = takeHomeIncome - existingDebt - livingCosts - monthlyPayment;
    if (!Number.isFinite(remaining)) throw new RangeError("Budget amounts are too large to calculate a finite balance.");
    return {takeHomeIncome, existingDebt, livingCosts, monthlyPayment, remaining};
  }

  const mountedForms = new WeakMap();

  function mount({getAssessmentAmount} = {}) {
    if (typeof document === "undefined") return () => {};
    const form = document.getElementById("planner-form");
    if (!form) return () => {};
    mountedForms.get(form)?.();
    const doc = form.ownerDocument;
    const byId = id => {
      const node = doc.getElementById(id);
      if (!node) throw new Error("Repayment planner is missing #" + id + ".");
      return node;
    };
    const amount = byId("planner-amount");
    const rate = byId("planner-rate");
    const term = byId("planner-term");
    const useAssessment = byId("planner-use-assessment");
    const compare = byId("planner-compare");
    const alternativeFields = byId("planner-alternative-fields");
    const alternativeTerm = byId("planner-alternative-term");
    const budgetToggle = byId("planner-budget");
    const budgetFields = byId("planner-budget-fields");
    const income = byId("planner-income");
    const debt = byId("planner-existing-debt");
    const costs = byId("planner-living-costs");
    const results = byId("planner-results");
    const status = byId("planner-status");
    const numberInputs = [amount, rate, term, alternativeTerm, income, debt, costs];
    const removers = [];
    const currency = new Intl.NumberFormat("en-US", {
      style: "currency", currency: "USD", minimumFractionDigits: 2, maximumFractionDigits: 2
    });
    const money = value => currency.format(Math.abs(value) < 0.005 ? 0 : value);
    const node = (tag, className, text) => {
      const element = doc.createElement(tag);
      if (className) element.className = className;
      if (text != null) element.textContent = text;
      return element;
    };
    const listen = (element, event, handler) => {
      element.addEventListener(event, handler);
      removers.push(() => element.removeEventListener(event, handler));
    };
    const setStatus = (text, error = false) => {
      status.textContent = text;
      status.dataset.error = String(error);
    };
    const clearValidity = () => numberInputs.forEach(input => input.setCustomValidity(""));
    const invalidate = () => {
      clearValidity();
      results.replaceChildren();
      setStatus("Calculate to see estimates for these values.");
    };
    const syncToggles = () => {
      alternativeFields.hidden = !compare.checked;
      alternativeTerm.disabled = !compare.checked;
      alternativeTerm.required = compare.checked;
      budgetFields.hidden = !budgetToggle.checked;
      for (const input of [income, debt, costs]) {
        input.disabled = !budgetToggle.checked;
        input.required = budgetToggle.checked;
      }
    };
    const entry = (list, label, value) => {
      const row = node("div");
      row.append(node("dt", null, label), node("dd", null, value));
      list.append(row);
    };
    const budgetResult = budget => {
      const shortfall = Math.round(budget.remaining * 100) < 0;
      const section = node("section", "budget-result" + (shortfall ? " budget-shortfall" : ""));
      section.append(node("h4", null, "Monthly budget after this payment"),
        node("strong", null, money(budget.remaining)));
      const breakdown = node("dl", "planner-total-list");
      entry(breakdown, "Take-home income", money(budget.takeHomeIncome));
      entry(breakdown, "Existing debt payments", money(budget.existingDebt));
      entry(breakdown, "Living costs", money(budget.livingCosts));
      entry(breakdown, "This loan payment", money(budget.monthlyPayment));
      section.append(breakdown, node("p", null, shortfall
        ? "The entered costs and this payment exceed your take-home income by " + money(-budget.remaining) + " per month."
        : "This is the balance after the costs you entered and this estimated loan payment."));
      return section;
    };
    const loanCard = (loan, title, budget) => {
      const card = node("article", "planner-card");
      card.append(node("h3", null, title), node("p", null, "Estimated monthly payment"),
        node("p", "planner-amount", money(loan.monthlyPayment)),
        node("p", null, loan.months + " months · " + loan.annualRate + "% annual nominal interest"));
      const totals = node("dl", "planner-total-list");
      entry(totals, "Principal", money(loan.principal));
      entry(totals, "Total interest", money(loan.totalInterest));
      entry(totals, "Total repayment", money(loan.totalRepayment));
      const bar = node("div", "cost-bar");
      bar.setAttribute("role", "img");
      bar.setAttribute("aria-label", "Total repayment: principal " + money(loan.principal) +
        ", interest " + money(loan.totalInterest) + ".");
      const principalShare = node("span", "cost-principal");
      const interestShare = node("span", "cost-interest");
      const principalPercent = Math.min(100, Math.max(0, 100 * (loan.principal / loan.totalRepayment)));
      principalShare.style.width = principalPercent + "%";
      interestShare.style.width = (100 - principalPercent) + "%";
      bar.append(principalShare, interestShare);
      card.append(totals, bar, node("p", "field-note", "Principal and interest share of total repayment."));
      if (budget) card.append(budgetResult(budget));
      return card;
    };
    const comparisonTable = (primary, alternative, primaryBudget, alternativeBudget) => {
      const section = node("section", "planner-comparison");
      section.append(node("h3", null, "Compare repayment terms"));
      const wrap = node("div", "table-wrap");
      wrap.tabIndex = 0;
      wrap.setAttribute("role", "region");
      wrap.setAttribute("aria-label", "Repayment term comparison");
      const table = node("table");
      const head = node("thead");
      const heading = node("tr");
      for (const label of ["Estimate", primary.months + " months", alternative.months + " months", "Alternative minus primary"]) {
        const cell = node("th", null, label);
        cell.scope = "col";
        heading.append(cell);
      }
      head.append(heading);
      const body = node("tbody");
      const values = [
        ["Monthly payment", primary.monthlyPayment, alternative.monthlyPayment],
        ["Total interest", primary.totalInterest, alternative.totalInterest],
        ["Total repayment", primary.totalRepayment, alternative.totalRepayment]
      ];
      if (primaryBudget && alternativeBudget) {
        values.push(["Monthly budget balance", primaryBudget.remaining, alternativeBudget.remaining]);
      }
      for (const [label, first, second] of values) {
        const row = node("tr");
        const title = node("th", null, label);
        title.scope = "row";
        const difference = second - first;
        row.append(title, node("td", null, money(first)), node("td", null, money(second)),
          node("td", null, (Math.round(difference * 100) > 0 ? "+" : "") + money(difference)));
        body.append(row);
      }
      table.append(head, body);
      wrap.append(table);
      section.append(wrap);
      return section;
    };
    const readNumber = (input, label, minimum, maximum = Infinity, integer = false, exclusiveMinimum = false) => {
      const value = input.valueAsNumber;
      try {
        finiteNumber(value, label, minimum, maximum, exclusiveMinimum);
        if (integer && !Number.isInteger(value)) throw new RangeError(label + " must be a whole number.");
      } catch (error) {
        input.setCustomValidity(error.message);
        input.reportValidity();
        throw error;
      }
      return value;
    };
    const submit = event => {
      event.preventDefault();
      clearValidity();
      results.replaceChildren();
      if (!form.reportValidity()) {
        setStatus("Complete the required planner fields with valid values.", true);
        return;
      }
      try {
        const principal = readNumber(amount, "Loan amount", 0, Infinity, false, true);
        const annualRate = readNumber(rate, "Annual nominal interest rate", 0, 100);
        const months = readNumber(term, "Term in months", 1, 600, true);
        const primary = calculateLoan({principal, annualRate, months});
        const alternative = compare.checked ? calculateLoan({principal, annualRate,
          months: readNumber(alternativeTerm, "Alternative term in months", 1, 600, true)}) : null;
        const budgetInputs = budgetToggle.checked ? {
          takeHomeIncome: readNumber(income, "Monthly take-home income", 0, Infinity, false, true),
          existingDebt: readNumber(debt, "Existing monthly debt payments", 0),
          livingCosts: readNumber(costs, "Monthly living costs", 0)
        } : null;
        const primaryBudget = budgetInputs ? calculateBudget(budgetInputs, primary.monthlyPayment) : null;
        const alternativeBudget = budgetInputs && alternative ? calculateBudget(budgetInputs, alternative.monthlyPayment) : null;
        const summary = node("div", "planner-summary");
        summary.append(loanCard(primary, "Primary plan", primaryBudget));
        if (alternative) summary.append(loanCard(alternative, "Alternative term", alternativeBudget));
        results.append(summary);
        if (alternative) results.append(comparisonTable(primary, alternative, primaryBudget, alternativeBudget));
        results.append(node("p", "field-note", "Estimates assume a fixed annual nominal rate, equal monthly payments and the first payment after one month. Fees, insurance, taxes, extra payments and rate changes are excluded. Displayed amounts are rounded; a lender’s final payment may differ."));
        setStatus(alternative ? "Estimates calculated for both repayment terms." : "Repayment estimate calculated.");
      } catch (error) {
        setStatus(error instanceof Error ? error.message : "Check the planner values and try again.", true);
      }
    };
    const copyAssessment = () => {
      let value;
      try { value = typeof getAssessmentAmount === "function" ? getAssessmentAmount() : null; }
      catch (_) { value = null; }
      if (typeof value !== "number" || !Number.isFinite(value) || value <= 0) {
        setStatus("Enter a valid requested loan amount in the assessment before copying it.", true);
        return;
      }
      amount.value = String(value);
      invalidate();
      amount.focus();
      setStatus("Assessment amount copied. Calculate to update your estimates.");
    };

    for (const input of [amount, rate, term]) input.required = true;
    if (!alternativeTerm.value) alternativeTerm.value = "60";
    useAssessment.type = "button";
    syncToggles();
    listen(form, "submit", submit);
    listen(form, "input", invalidate);
    listen(form, "change", invalidate);
    listen(compare, "change", syncToggles);
    listen(budgetToggle, "change", syncToggles);
    listen(useAssessment, "click", copyAssessment);
    const unmount = () => {
      removers.forEach(remove => remove());
      mountedForms.delete(form);
    };
    mountedForms.set(form, unmount);
    return unmount;
  }

  const api = {calculateLoan, calculateBudget, mount};
  globalThis.CreditLensPlanner = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})();
