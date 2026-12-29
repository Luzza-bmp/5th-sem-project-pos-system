1. Cashier generates invoice
   
   Customer purchases products worth Rs. 500 and selects Khalti.
2. Pasaley contacts Khalti
   
   Your backend sends a payment initiation request for 50,000 paisa.
3. Khalti returns a payment URL
   
   Your backend receives a pidx and payment_url.
4. Pasaley generates QR
   
   The QR contains the Khalti payment URL.
5. Customer scans QR
   
   The customer's phone opens the Khalti-hosted payment page.
6. Customer completes sandbox payment
   
   They enter Khalti's provided test account details.
7. Pasaley verifies payment
   
   Your backend sends the stored pidx to Khalti's lookup API.
8. Payment confirmed
   
   If Khalti reports Completed and the amount and transaction match, Pasaley marks the invoice paid and finalizes stock deduction.  