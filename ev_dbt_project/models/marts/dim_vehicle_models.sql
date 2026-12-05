select distinct
    vehicle_model_key, make, model, model_year, ev_type
from {{ ref('stg_ev_registrations') }}
