"use strict";

// Presentation copy only: these keys and option values match the saved model.
window.CreditLensFieldCopy = {
  labels: {
    loan_amount: "Loan amount requested (USD)",
    annual_inc: "Yearly income (USD)",
    dti_percent: "Income used for existing debt payments (%)",
    fico_midpoint: "Credit score (FICO, 300–850)",
    employment_years: "Years employed",
    credit_history_years: "Years since your first credit account",
    delinq_2yrs: "Missed-payment records in the last 2 years",
    inq_last_6mths: "Loan or credit applications in the last 6 months",
    state: "US state or district",
    home_ownership: "Housing situation",
    purpose: "Reason for the loan",
    application_type: "Who is applying?"
  },
  help: {
    loan_amount: "Enter the loan principal requested in US dollars, as required by the current saved model.",
    annual_inc: "Enter the applicant’s reported yearly income in US dollars.",
    dti_percent: "Use the existing debt-to-income percentage recorded for the application, from 0 to 100.",
    fico_midpoint: "Enter the FICO score reported for this application; this field does not accept a CIBIL score as an equivalent.",
    employment_years: "Enter employment length in years, using 0 for less than one year and 10 for ten years or more.",
    credit_history_years: "Enter the number of years between the first recorded credit account and the loan application.",
    delinq_2yrs: "Number of recorded late-payment incidents (30 days or more overdue) in the past two years.",
    inq_last_6mths: "Count the lender credit checks recorded on the credit report in the past six months.",
    state: "Select the US application region required by the current model; these codes do not represent Indian states.",
    home_ownership: "Choose the housing category recorded on the original application.",
    purpose: "Choose the purpose for which the applicant requested the loan.",
    application_type: "Choose whether this is one person’s application or a joint application."
  },
  options: {
    home_ownership: {
      ANY: "Not specified in the source record",
      MORTGAGE: "Home with an outstanding home loan",
      OWN: "Own home",
      RENT: "Rented home",
      NONE: "No recorded housing status",
      OTHER: "Another housing arrangement"
    },
    purpose: {
      car: "Vehicle purchase",
      credit_card: "Pay off credit card debt",
      debt_consolidation: "Combine existing debts into one loan",
      home_improvement: "Home repairs or renovation",
      house: "Home purchase",
      major_purchase: "A large purchase",
      medical: "Medical expenses",
      moving: "Moving or relocation",
      other: "Another purpose",
      renewable_energy: "Renewable energy installation",
      small_business: "Small business expenses",
      vacation: "Travel or holiday",
      wedding: "Wedding expenses",
      educational: "Education expenses"
    },
    application_type: {
      Individual: "Applying alone",
      "Joint App": "Applying jointly with another person"
    },
    state: {
      AK: "Alaska", AL: "Alabama", AR: "Arkansas", AZ: "Arizona", CA: "California",
      CO: "Colorado", CT: "Connecticut", DC: "District of Columbia", DE: "Delaware",
      FL: "Florida", GA: "Georgia", HI: "Hawaii", IA: "Iowa", ID: "Idaho",
      IL: "Illinois", IN: "Indiana", KS: "Kansas", KY: "Kentucky", LA: "Louisiana",
      MA: "Massachusetts", MD: "Maryland", ME: "Maine", MI: "Michigan", MN: "Minnesota",
      MO: "Missouri", MS: "Mississippi", MT: "Montana", NC: "North Carolina",
      ND: "North Dakota", NE: "Nebraska", NH: "New Hampshire", NJ: "New Jersey",
      NM: "New Mexico", NV: "Nevada", NY: "New York", OH: "Ohio", OK: "Oklahoma",
      OR: "Oregon", PA: "Pennsylvania", RI: "Rhode Island", SC: "South Carolina",
      SD: "South Dakota", TN: "Tennessee", TX: "Texas", UT: "Utah", VA: "Virginia",
      VT: "Vermont", WA: "Washington", WI: "Wisconsin", WV: "West Virginia", WY: "Wyoming"
    }
  }
};
