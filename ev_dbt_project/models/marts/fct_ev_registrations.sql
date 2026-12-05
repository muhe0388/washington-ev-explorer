-- One row per registered vehicle in the current snapshot, not a sale event.
select
    vehicle_id,
    vehicle_model_key,
    location_key,
    electric_range_miles,
    cafv_eligibility,
    extract_run_id,
    extracted_at,
    1::integer as vehicle_count
from {{ ref('stg_ev_registrations') }}
