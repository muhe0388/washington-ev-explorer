with extracted as (
    select
        raw_record:dol_vehicle_id::varchar as vehicle_id,
        upper(trim(raw_record:make::varchar)) as make,
        upper(trim(raw_record:model::varchar)) as model,
        try_to_number(raw_record:model_year::varchar)::integer as model_year,
        raw_record:ev_type::varchar as ev_type,
        upper(trim(raw_record:state::varchar)) as state,
        coalesce(nullif(trim(raw_record:county::varchar), ''), 'Unknown') as county,
        coalesce(nullif(trim(raw_record:city::varchar), ''), 'Unknown') as city,
        coalesce(nullif(trim(raw_record:zip_code::varchar), ''), 'Unknown') as postal_code,
        try_to_number(raw_record:electric_range::varchar) as electric_range_miles,
        raw_record:cafv_type::varchar as cafv_eligibility,
        extract_run_id,
        extracted_at
    from {{ source('ev_raw', 'raw_ev_registrations') }}
), keyed as (
    select *,
        md5(to_json(array_construct(make, model, model_year, ev_type))) as vehicle_model_key,
        md5(to_json(array_construct(state, county, city, postal_code))) as location_key
    from extracted
    where state = 'WA'
)
select * from keyed
