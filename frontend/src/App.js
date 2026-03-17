import React, { useState, useEffect } from 'react';
import './App.css';
import config from './config';
import { buildDictionaryFromALS } from './utils/alsDictionary';
import api from './api/client';

const { API_URL } = config;

// Fallback when API does not return sdtm_domain_generation_config (e.g. protocol mode)
const FALLBACK_SDTM_DOMAIN_CONFIG = {
  one_record_per_subject: { label: 'One Record Per Subject (No Questions)', domains: ['DM', 'TA', 'TE', 'TV', 'TI', 'TS'], config_required: false },
  visit_based: { label: 'Visit-Based Domains', domains: ['SV'], config_required: true, questions: [
    { key: 'avg_visits_per_subject', label: 'Average number of visits per subject', from_protocol_or_ta: true },
    { key: 'pct_subjects_attending', label: '% of subjects attending visits', default: 1.0 }
  ]},
  event_based: { label: 'Event-Based Domains', domains: ['AE', 'MH', 'DV', 'CE', 'IE', 'CO', 'DS', 'SU', 'SC'], config_required: true, defaults_by_domain: { AE: { pct_subjects: 0.3, avg_max_per_subject: 2 }, MH: { pct_subjects: 0.5, avg_max_per_subject: 2 }, DV: { pct_subjects: 0.5, avg_max_per_subject: 2 }, CE: { pct_subjects: 0.5, avg_max_per_subject: 2 }, IE: { pct_subjects: 0.5, avg_max_per_subject: 2 }, CO: { pct_subjects: 0.3, avg_max_per_subject: 2 }, DS: { pct_subjects: 0.5, avg_max_per_subject: 2 }, SU: { pct_subjects: 0.3, avg_max_per_subject: 2 }, SC: { pct_subjects: 0.5, avg_max_per_subject: 2 } }},
  intervention: { label: 'Intervention Domains', domains: ['CM', 'EX', 'DA'], config_required: true, defaults_by_domain: { CM: { pct_subjects: 0.4, avg_max_per_subject: 3 }, EX: { pct_subjects: 0.5, avg_max_per_subject: 2 }, DA: { pct_subjects: 0.5, avg_max_per_subject: 2 } }},
  findings: { label: 'Findings Domains', domains: ['LB', 'VS', 'PE', 'EG', 'QS', 'MB', 'MS', 'PC', 'PP', 'FA'], config_required: true, defaults_by_domain: {} },
  derived: { label: 'Derived / No Questions', domains: ['RELREC', 'SUPPQUAL'], config_required: false }
};

// SDTM Domain Record Configuration Table: fallback if API doesn't return sdtm_domain_record_config
const FALLBACK_SDTM_RECORD_CONFIG = [
  { domain: 'DM', domain_label: 'Demographics', input1_label: 'No. of patients', input1_type: 'auto', input1_default: '(all subjects)', input2_label: '', input2_type: null, input2_default: '', input3_label: '', input3_type: null, input3_default: '', knob_map: 'one_record' },
  { domain: 'SV', domain_label: 'Subject Visits', input1_label: 'Avg visits per subject', input1_type: 'auto', input1_default: '(from protocol/TA)', input2_label: '% of subjects attending visits', input2_type: 'enter', input2_default: 1.0, input3_label: '', input3_type: null, input3_default: '', knob_map: 'sv' },
  { domain: 'AE', domain_label: 'Adverse Events', input1_label: 'No. of subjects with adverse events', input1_type: 'enter', input1_default: 0.3, input2_label: 'Avg AE per subject', input2_type: 'enter', input2_default: 2, input3_label: '', input3_type: null, input3_default: '', knob_map: 'event_rate' },
  { domain: 'CM', domain_label: 'Concomitant Medications', input1_label: 'No. of subjects on concomitant meds', input1_type: 'enter', input1_default: 0.4, input2_label: 'Avg medications per subject', input2_type: 'enter', input2_default: 3, input3_label: '', input3_type: null, input3_default: '', knob_map: 'event_rate' },
  { domain: 'LB', domain_label: 'Labs', input1_label: 'No. of subjects', input1_type: 'auto', input1_default: '(all subjects)', input2_label: 'No. of lab tests per visit', input2_type: 'enter', input2_default: 5, input3_label: 'No. of lab timepoints per visit', input3_type: 'enter', input3_default: 1, knob_map: 'per_visit' },
  { domain: 'VS', domain_label: 'Vital Signs', input1_label: 'No. of subjects', input1_type: 'auto', input1_default: '(all subjects)', input2_label: 'No. of assessments per visit', input2_type: 'enter', input2_default: 1, input3_label: 'No. of VS timepoints per visit', input3_type: 'enter', input3_default: 1, knob_map: 'per_visit' },
];

function App() {
  const [currentStep, setCurrentStep] = useState(0); // 0 = selection screen, 1+ = workflow steps
  const [selectedMode, setSelectedMode] = useState(null);
  const [jobId, setJobId] = useState(null);
  const [domains, setDomains] = useState({});
  const [, setFileInfo] = useState([]);
  const [selectedFiles, setSelectedFiles] = useState([]);
  const [outputFormat, setOutputFormat] = useState('csv');
  const [volumeConfig, setVolumeConfig] = useState({
    num_subjects: 100,
    domain_rows: {}
  });
  const [discrepancyConfig, setDiscrepancyConfig] = useState({});
  const [taxonomy, setTaxonomy] = useState(null);
  const [jobStatus, setJobStatus] = useState(null);
  const [uploading, setUploading] = useState(false);
  const [protocolData, setProtocolData] = useState(null);
  const [protocolDatasetNameEdits, setProtocolDatasetNameEdits] = useState({}); // { originalName: editedName } for protocol-extracted dataset names
  const [protocolJobId, setProtocolJobId] = useState(null);
  const [editingProtocol, setEditingProtocol] = useState(false);
  const [availableDatasets, setAvailableDatasets] = useState(null);
  const [selectedEDCDatasets, setSelectedEDCDatasets] = useState([]);
  const [selectedNonEDCDatasets, setSelectedNonEDCDatasets] = useState([]);
  const [selectedNonEDCSources, setSelectedNonEDCSources] = useState([]);
  const [loadingDatasets, setLoadingDatasets] = useState(false);
  const [generationConfig, setGenerationConfig] = useState({
    num_subjects: 100,
    unplanned_visit_pct: 10,
    records_per_dataset: {},
    domain_knobs: {}, // SDTM domain generation (event_rate:P@MAX, per_visit:N)
    sv_attendance_pct: 1.0  // SV: % of subjects attending visits (0–1)
  });
  // Allow clearing and retyping numbers in Domain Record Configuration (value can be empty while editing)
  const [recordConfigOverrides, setRecordConfigOverrides] = useState({});
  const setRecordConfigOverride = (key, val) => setRecordConfigOverrides(prev => ({ ...prev, [key]: val }));
  const clearRecordConfigOverride = (key) => setRecordConfigOverrides(prev => { const n = { ...prev }; delete n[key]; return n; });
  const [selectedTherapeuticArea, setSelectedTherapeuticArea] = useState(null);
  const [taConfig, setTaConfig] = useState({
    num_visits: 5,
    days_between_visits: 28,
    male_ratio: 0.5,
    age_min: 18,
    age_max: 75
  });
  const [alsJobId, setAlsJobId] = useState(null);
  const [alsStructure, setAlsStructure] = useState(null);
  const [alsNumSubjects, setAlsNumSubjects] = useState(100);
  const [alsUseOllama, setAlsUseOllama] = useState(true);
  const [alsDictionary, setAlsDictionary] = useState(null);
  const [selectedALSDatasets, setSelectedALSDatasets] = useState([]); // which ALS template datasets to generate
  const [selectedDataset, setSelectedDataset] = useState(null);
  const [fieldSearchTerm, setFieldSearchTerm] = useState('');
  const [showAllFields, setShowAllFields] = useState(false);
  const [backendError, setBackendError] = useState(null);
  const [variableMetadata, setVariableMetadata] = useState({}); // { domain: [ { name, label, datatype, length, format } ] }
  const [variableMetadataForm, setVariableMetadataForm] = useState({ domain: 'DM', name: '', label: '', datatype: 'text', length: '', format: '' });
  const [customDatasets, setCustomDatasets] = useState([]); // [ { code, name, variables: [ { name, label, datatype, length, format, is_date?, is_time? } ] } ]
  const [customDatasetForm, setCustomDatasetForm] = useState({ code: '', name: '', variables: [] });
  const [suggestingVariablesFor, setSuggestingVariablesFor] = useState(null); // code of custom dataset being suggested
  const [loadingCdashIg, setLoadingCdashIg] = useState(false);
  const [storedGenerations, setStoredGenerations] = useState([]);
  const [selectedResultsJobId, setSelectedResultsJobId] = useState(null);
  const [jobFilesForResults, setJobFilesForResults] = useState({ clean: [], discrepant: [] });
  const [previewModal, setPreviewModal] = useState({ open: false, columns: [], rows: [], fileName: '', loading: false });
  const [homeViewJobId, setHomeViewJobId] = useState(null);
  const [homeViewJobFiles, setHomeViewJobFiles] = useState({ clean: [], discrepant: [] });
  const [homeStoredGenerations, setHomeStoredGenerations] = useState([]);
  const [mainPage, setMainPage] = useState('home'); // 'home' | 'datasets'
  const [datasetsTab, setDatasetsTab] = useState('clean'); // 'clean' | 'discrepant'
  const [selectedFilePreview, setSelectedFilePreview] = useState(null); // { type, file } -> show inline preview
  const [inlinePreviewData, setInlinePreviewData] = useState(null); // { columns, rows, fileName }

  // When ALS dictionary has datasets, default selected ALSDatasets to all
  useEffect(() => {
    if (selectedMode !== 'als' || !alsDictionary?.datasets?.length) return;
    setSelectedALSDatasets(prev => 
      prev.length === 0 ? alsDictionary.datasets.map(d => d.id) : prev
    );
  }, [selectedMode, alsDictionary]);

  // Fetch dataset catalog for ALS step 2 (non-EDC options; use TA "Other")
  useEffect(() => {
    if (selectedMode !== 'als' || currentStep !== 2 || !alsStructure) return;
    if (availableDatasets && availableDatasets.non_edc_catalog) return;
    let cancelled = false;
    setLoadingDatasets(true);
    api.getDatasets('Other')
      .then(data => {
        if (!cancelled && data) setAvailableDatasets(data);
      })
      .catch(() => {})
      .finally(() => { if (!cancelled) setLoadingDatasets(false); });
    return () => { cancelled = true; };
  }, [selectedMode, currentStep, alsStructure, availableDatasets]);

  // When we have ALS structure (e.g. from upload) but no dictionary preview, build it from structure
  useEffect(() => {
    if (!alsStructure) return;
    const hasDictionary = alsDictionary && alsDictionary.datasets && alsDictionary.datasets.length > 0;
    if (hasDictionary) return;
    
    console.log('Building dictionary from ALS structure:', {
      hasForms: !!alsStructure.forms,
      formsCount: alsStructure.forms?.length || 0,
      hasFormNames: !!alsStructure.form_names,
      formNamesCount: alsStructure.form_names?.length || 0,
      hasFieldsByForm: !!alsStructure.fields_by_form,
      fieldsByFormKeys: Object.keys(alsStructure.fields_by_form || {}),
      hasFields: !!alsStructure.fields,
      fieldsCount: alsStructure.fields?.length || 0
    });
    
    const built = buildDictionaryFromALS(alsStructure);
    if (built && built.datasets && built.datasets.length > 0) {
      console.log('Dictionary built successfully:', {
        datasetCount: built.datasets.length,
        datasets: built.datasets.map(d => ({ name: d.name, fieldCount: d.fieldCount }))
      });
      setAlsDictionary(built);
      setSelectedDataset(built.datasets[0].id);
    } else {
      console.warn('Dictionary build returned empty or null:', built);
    }
  }, [alsStructure, alsDictionary]);

  // Normalize taxonomy so every category has subcategories (UI and presets expect category.subcategories[].checks)
  const normalizeTaxonomy = (data) => {
    if (!data?.categories?.length) return data;
    return {
      ...data,
      categories: data.categories.map(cat => {
        if (cat.subcategories && Array.isArray(cat.subcategories) && cat.subcategories.length > 0) {
          return cat;
        }
        if (cat.checks && Array.isArray(cat.checks)) {
          return {
            ...cat,
            subcategories: [{ id: 'checks', name: 'Checks', checks: cat.checks }]
          };
        }
        return { ...cat, subcategories: [] };
      })
    };
  };

  // Load discrepancy taxonomy on mount
  useEffect(() => {
    setBackendError(null);
    api.getTaxonomy()
      .then(data => {
        const normalized = normalizeTaxonomy(data);
        setTaxonomy(normalized);
        initializeDiscrepancyConfig(normalized);
      })
      .catch(err => {
        console.error('Failed to load taxonomy:', err);
        setBackendError(err?.message || 'Backend not reachable.');
      });
  }, []);

  // Poll job status when generating (including ALS)
  useEffect(() => {
    if (currentStep === 4 && (jobId || alsJobId)) {
      const activeJobId = jobId || alsJobId;
      let errorCount = 0;
      let notFoundCount = 0;
      const maxErrors = 10; // Increased for network issues
      const maxNotFound = 5; // Allow 5 "not found" responses before giving up
      
      const interval = setInterval(() => {
        api.getStatus(activeJobId)
          .then(status => {
            if (status == null) {
              notFoundCount++;
              console.warn(`Job ${jobId} not found (${notFoundCount}/${maxNotFound}) - might be starting...`);
              if (notFoundCount >= maxNotFound) {
                clearInterval(interval);
                alert(`Job ${jobId} was not found on the server. The generation may have failed to start. Please check the backend logs and try again.`);
              }
              return null;
            }
            return status;
          })
          .then(status => {
            if (!status) {
              // Job not found, but don't increment error count
              return;
            }
            
            // Reset counters on success
            errorCount = 0;
            notFoundCount = 0;
            setJobStatus(status);
            
            if (status.status === 'completed' || status.status === 'failed' || status.status === 'error') {
              clearInterval(interval);
              if (status.status === 'completed') {
                setCurrentStep(5);
                setCustomDatasets([]); // do not carry over custom datasets for next generation
              } else if (status.status === 'error' || status.status === 'failed') {
                console.error('Job failed:', status.error || status.message);
                const errorMsg = status.error || status.message || 'Unknown error';
                alert(`Generation failed: ${errorMsg}`);
              }
            }
          })
          .catch(err => {
            errorCount++;
            console.error(`Failed to get status (${errorCount}/${maxErrors}):`, err.message || err);
            
            if (errorCount >= maxErrors) {
              console.error('Too many errors, stopping status polling');
              clearInterval(interval);
              alert(`Lost connection to server after ${maxErrors} attempts. Please:\n1. Check if backend is running on ${API_URL}\n2. Check browser console for details\n3. Refresh the page and check backend logs`);
            }
          });
      }, 2000); // Poll every 2 seconds

      return () => clearInterval(interval);
    }
  }, [currentStep, jobId, alsJobId]);

  // On Step 5: load stored generations; default selected run to current job when entering step 5
  useEffect(() => {
    if (currentStep !== 5) return;
    const activeId = jobId || alsJobId;
    if (activeId) setSelectedResultsJobId(prev => (prev == null ? activeId : prev));
    api.getGenerations().then(list => setStoredGenerations(Array.isArray(list) ? list : [])).catch(() => setStoredGenerations([]));
  }, [currentStep, jobId, alsJobId]);

  useEffect(() => {
    if (!selectedResultsJobId) {
      setJobFilesForResults({ clean: [], discrepant: [] });
      return;
    }
    api.getJobFiles(selectedResultsJobId)
      .then(files => setJobFilesForResults({ clean: files.clean || [], discrepant: files.discrepant || [] }))
      .catch(() => setJobFilesForResults({ clean: [], discrepant: [] }));
  }, [selectedResultsJobId]);

  // First page: load stored generations when on step 0
  useEffect(() => {
    if (currentStep !== 0) return;
    api.getGenerations().then(list => setHomeStoredGenerations(Array.isArray(list) ? list : [])).catch(() => setHomeStoredGenerations([]));
  }, [currentStep]);

  // Datasets page: load stored generations when viewing Datasets
  useEffect(() => {
    if (mainPage !== 'datasets') return;
    api.getGenerations().then(list => setHomeStoredGenerations(Array.isArray(list) ? list : [])).catch(() => setHomeStoredGenerations([]));
  }, [mainPage]);

  useEffect(() => {
    if (!homeViewJobId) {
      setHomeViewJobFiles({ clean: [], discrepant: [] });
      return;
    }
    api.getJobFiles(homeViewJobId)
      .then(files => setHomeViewJobFiles({ clean: files.clean || [], discrepant: files.discrepant || [] }))
      .catch(() => setHomeViewJobFiles({ clean: [], discrepant: [] }));
  }, [homeViewJobId]);

  const initializeDiscrepancyConfig = (taxonomyData) => {
    if (!taxonomyData?.categories?.length) return;
    const config = {};
    taxonomyData.categories.forEach(category => {
      const subcats = category.subcategories && Array.isArray(category.subcategories)
        ? category.subcategories
        : (category.checks && Array.isArray(category.checks)
          ? [{ id: 'checks', name: 'Checks', checks: category.checks }]
          : []);
      config[category.id] = {
        enabled: true,
        subcategories: {}
      };
      subcats.forEach(subcategory => {
        const checks = subcategory.checks && Array.isArray(subcategory.checks) ? subcategory.checks : [];
        config[category.id].subcategories[subcategory.id] = {
          enabled: true,
          checks: {}
        };
        checks.forEach(check => {
          config[category.id].subcategories[subcategory.id].checks[check.id] = {
            enabled: true,
            percentage: check.default_pct ?? 0
          };
        });
      });
    });
    setDiscrepancyConfig(config);
  };

  const handleProtocolUpload = async (event) => {
    const file = event.target.files[0];
    if (!file) {
      return;
    }

    setUploading(true);
    const formData = new FormData();
    formData.append('file', file);

    try {
      console.log(`Uploading protocol: ${file.name}, Size: ${file.size}, Type: ${file.type}`);
      const data = await api.parseProtocol(file);
      console.log('Protocol parsed successfully:', data);
      console.log('Parsed data structure:', data.parsed_data);
      console.log('Extracted fields:', {
        protocol_number: data.parsed_data?.protocol_number,
        study_title: data.parsed_data?.study_title,
        therapeutic_area: data.parsed_data?.therapeutic_area,
        indication: data.parsed_data?.indication,
        phase: data.parsed_data?.phase,
        sample_size: data.parsed_data?.sample_size_from_protocol,
        visit_schedule: data.parsed_data?.visit_schedule,
        eligibility: data.parsed_data?.eligibility,
        datasets_from_protocol: data.parsed_data?.datasets_from_protocol
      });
      
      if (!data.parsed_data) {
        console.error('No parsed_data in response!');
        alert('Warning: Protocol parsed but no data extracted. The document may not contain extractable information, or extraction confidence was too low.');
      }
      
      setProtocolJobId(data.job_id);
      setJobId(data.job_id); // Also set main jobId
      setProtocolData(data.parsed_data || {});
      setProtocolDatasetNameEdits({}); // reset editable dataset names when new protocol is parsed
      setEditingProtocol(true);
      
    } catch (error) {
      console.error('Protocol parsing error:', error);
      const msg = error?.message || '';
      const isNetworkError = msg === 'Failed to fetch' || msg.includes('NetworkError') || msg.includes('Load failed');
      const hint = isNetworkError
        ? ' Check that the backend is running (e.g. python start_server.py in backend/) and reachable at ' + API_URL + '.'
        : '';
      alert('Protocol parsing failed: ' + msg + hint);
    } finally {
      setUploading(false);
    }
  };

  const handleSaveProtocolData = async () => {
    // Validate therapeutic area is selected
    if (!protocolData?.therapeutic_area) {
      alert('Please select a therapeutic area to continue. The therapeutic area is required to determine which datasets are available.');
      return;
    }
    
    // Save edited protocol data
    setEditingProtocol(false);
    
    // Initialize generation config with protocol data (default 100 if protocol has no sample size)
    if (protocolData?.sample_size_from_protocol != null) {
      setGenerationConfig(prev => ({
        ...prev,
        num_subjects: Math.max(1, parseInt(protocolData.sample_size_from_protocol, 10) || 100)
      }));
    }
    
    // Fetch available datasets based on therapeutic area from protocol
    setLoadingDatasets(true);
    try {
      const data = await api.getDatasets(protocolData.therapeutic_area);
      setAvailableDatasets(data);
      const mappedCodes = [...new Set(Object.values(protocolData.dataset_to_catalog_mapping || {}))].filter(Boolean);
      const edcCodes = (data?.edc_datasets || []).map(ds => ds.code);
      const nonEdcCodes = (data?.non_edc_datasets || []).map(ds => ds.code);
      setSelectedEDCDatasets(mappedCodes.filter(c => edcCodes.includes(c)));
      setSelectedNonEDCDatasets(mappedCodes.filter(c => nonEdcCodes.includes(c)));
      const nonEdcCatalog = data?.non_edc_catalog || {};
      const sourcesWithSelected = Object.entries(nonEdcCatalog).filter(([, info]) =>
        (info?.datasets || []).some(ds => mappedCodes.includes(ds))
      ).map(([key]) => key);
      setSelectedNonEDCSources(sourcesWithSelected);
      setCurrentStep(1.5);
    } catch (error) {
      console.error('Error fetching datasets:', error);
      alert('Error fetching datasets: ' + (error.message || 'Please try again.'));
    } finally {
      setLoadingDatasets(false);
    }
  };

  const handleALSTemplateUpload = async (event) => {
    const file = event.target.files[0];
    if (!file) {
      return;
    }

    if (!file.name.endsWith('.xlsx') && !file.name.endsWith('.xls')) {
      alert('Please upload an Excel file (.xlsx or .xls)');
      return;
    }

    setUploading(true);
    const formData = new FormData();
    formData.append('file', file);

    try {
      console.log(`Uploading ALS template: ${file.name}`);
      const data = await api.uploadALSTemplate(file);
      console.log('=== ALS UPLOAD RESPONSE ===');
      console.log('Full response:', data);
      console.log('Structure keys:', Object.keys(data.structure || {}));
      console.log('form_names:', data.structure?.form_names);
      console.log('forms array length:', data.structure?.forms?.length);
      console.log('fields array length:', data.structure?.fields?.length);
      console.log('fields_by_form keys:', Object.keys(data.structure?.fields_by_form || {}));
      console.log('fields_by_form key count:', Object.keys(data.structure?.fields_by_form || {}).length);
      
      // Inspect first field to see its structure
      if (data.structure?.fields && data.structure.fields.length > 0) {
        const firstField = data.structure.fields[0];
        console.log('First field object:', firstField);
        console.log('First field keys:', Object.keys(firstField));
        console.log('First field formname:', firstField.formname);
        console.log('First field form_name:', firstField.form_name);
        console.log('First field formoid:', firstField.formoid);
        console.log('First field variablename:', firstField.variablename);
        console.log('First field variable_nam:', firstField.variable_nam);
        console.log('First field fieldlabel:', firstField.fieldlabel);
        console.log('First field field_label:', firstField.field_label);
      }
      
      // Inspect first form to see its structure
      if (data.structure?.forms && data.structure.forms.length > 0) {
        const firstForm = data.structure.forms[0];
        console.log('First form object:', firstForm);
        console.log('First form keys:', Object.keys(firstForm));
        console.log('First form formname:', firstForm.formname);
        console.log('First form form_name:', firstForm.form_name);
      }
      
      // Check if fields_by_form has any entries
      const fieldsByForm = data.structure?.fields_by_form || {};
      if (Object.keys(fieldsByForm).length > 0) {
        const firstKey = Object.keys(fieldsByForm)[0];
        console.log('First fields_by_form key:', firstKey);
        console.log('Fields for that key:', fieldsByForm[firstKey]);
        console.log('Field count for that key:', fieldsByForm[firstKey]?.length);
      } else {
        console.warn('fields_by_form is EMPTY!');
      }
      
      setAlsJobId(data.job_id);
      setJobId(data.job_id);
      setAlsStructure(data.structure);
      
      // Build dictionary from ALS metadata
      const dictionary = buildDictionaryFromALS(data.structure);
      console.log('Dictionary built from upload:', dictionary);
      setAlsDictionary(dictionary);
      // Auto-select first dataset
      if (dictionary && dictionary.datasets && dictionary.datasets.length > 0) {
        setSelectedDataset(dictionary.datasets[0].id);
      } else {
        console.warn('Dictionary is empty after upload - will retry in useEffect');
      }
      
      setCurrentStep(1.5); // Go to ALS configuration step
      
    } catch (error) {
      console.error('ALS template upload error:', error);
      alert('ALS template upload failed: ' + error.message);
    } finally {
      setUploading(false);
    }
  };

  const handleALSGenerate = async () => {
    if (!alsJobId) {
      alert('Please upload an ALS template first');
      return;
    }

    const numSubjects = Number(alsNumSubjects) || 100;
    if (numSubjects < 1 || numSubjects > 10000) {
      alert('Number of subjects must be between 1 and 10,000');
      return;
    }

    setCurrentStep(4); // Go to generation progress step

    // Debug: Log discrepancy config
    console.log('🔍 DEBUG: Sending ALS generation request with:');
    console.log('  - inject_discrepancies: true');
    console.log('  - discrepancy_config:', discrepancyConfig);
    console.log('  - discrepancy_config keys:', Object.keys(discrepancyConfig || {}));
    console.log('  - discrepancy_config empty?', !discrepancyConfig || Object.keys(discrepancyConfig).length === 0);

    try {
      const response = await fetch(`${API_URL}/api/generate-als-data`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          job_id: alsJobId,
          num_subjects: numSubjects,
          use_ollama: alsUseOllama,
          inject_discrepancies: true,
          discrepancy_config: discrepancyConfig,
          selected_non_edc_sources: selectedNonEDCSources && selectedNonEDCSources.length > 0 ? selectedNonEDCSources : undefined,
          selected_datasets: (selectedNonEDCDatasets && selectedNonEDCDatasets.length > 0) ? selectedNonEDCDatasets : undefined,
          output_format: outputFormat,
          custom_datasets: customDatasets && customDatasets.length > 0 ? customDatasets : undefined,
          domain_knobs: generationConfig.domain_knobs && Object.keys(generationConfig.domain_knobs).length > 0 ? generationConfig.domain_knobs : undefined,
          unplanned_visit_pct: generationConfig.unplanned_visit_pct != null ? generationConfig.unplanned_visit_pct / 100 : undefined
        })
      });

      if (!response.ok) {
        const errorData = await response.json().catch(() => ({ detail: 'Unknown error' }));
        throw new Error(errorData.detail || `HTTP error! status: ${response.status}`);
      }

      const data = await response.json();
      console.log('ALS generation started:', data);
      
    } catch (error) {
      console.error('ALS generation failed:', error);
      alert('Generation failed: ' + error.message);
      setCurrentStep(3); // Go back to discrepancy configuration
    }
  };

  const handleFileUpload = async (event) => {
    const files = event.target.files;
    if (!files || files.length === 0) {
      alert('Please select a file to upload');
      return;
    }

    setUploading(true);
    const formData = new FormData();
    for (let file of files) {
      formData.append('files', file);
      console.log(`Adding file to upload: ${file.name} (${file.size} bytes)`);
    }

    try {
      console.log(`Uploading to: ${API_URL}/api/upload`);
      const response = await fetch(`${API_URL}/api/upload`, {
        method: 'POST',
        body: formData
      });

      console.log(`Response status: ${response.status}`);

      if (!response.ok) {
        let errorMessage = 'Upload failed';
        try {
          const errorData = await response.json();
          errorMessage = errorData.detail || errorData.message || `HTTP error! status: ${response.status}`;
        } catch (e) {
          errorMessage = `HTTP error! status: ${response.status}. ${response.statusText}`;
        }
        throw new Error(errorMessage);
      }

      const data = await response.json();
      console.log('Upload successful:', data);
      
      if (!data.job_id) {
        throw new Error('Invalid response: missing job_id');
      }
      
      if (!data.domains || Object.keys(data.domains).length === 0) {
        throw new Error('No files detected. Please ensure files are in supported formats: CSV, Excel, Parquet, JSON, Text, or ZIP.');
      }
      
      setJobId(data.job_id);
      setDomains(data.domains);
      setFileInfo(data.file_info || []);
      
      // Initialize selected files (all files by default, in order)
      setSelectedFiles(Object.keys(data.domains));
      
      // Initialize volume config with actual row counts from uploaded files
      const domainRows = {};
      Object.keys(data.domains).forEach(domain => {
        // Use total_rows from uploaded file as default, not 0
        domainRows[domain] = data.domains[domain].total_rows || data.domains[domain].sample_rows || 100;
      });
      setVolumeConfig(prev => ({ ...prev, domain_rows: domainRows }));
      
      setCurrentStep(2);
    } catch (error) {
      console.error('Upload error:', error);
      alert('Upload failed: ' + error.message + '\n\nPlease check:\n1. Backend is running on http://localhost:8000\n2. File is a valid ZIP containing CSV files\n3. Check browser console for details');
    } finally {
      setUploading(false);
    }
  };

  const handleGenerate = async () => {
    if (selectedMode === 'protocol' || selectedMode === 'therapeutic_area') {
      if (selectedEDCDatasets.length === 0 && selectedNonEDCDatasets.length === 0) {
        alert('Please select at least one dataset to generate');
        return;
      }
    } else {
      if (selectedFiles.length === 0) {
        alert('Please select at least one file to generate');
        return;
      }
    }
    
    setCurrentStep(4);
    
    try {
      // Create job if needed for protocol/therapeutic area mode
      let finalJobId = jobId || protocolJobId;
      if (!finalJobId && (selectedMode === 'protocol' || selectedMode === 'therapeutic_area')) {
        finalJobId = (selectedMode === 'protocol' ? 'protocol-' : 'ta-') + Date.now();
        setJobId(finalJobId);
        if (selectedMode === 'protocol') {
          setProtocolJobId(finalJobId);
        }
      }
      
      const rawNumSubjects = (selectedMode === 'protocol' || selectedMode === 'therapeutic_area') ? generationConfig.num_subjects : volumeConfig.num_subjects;
      const requestBody = {
        job_id: finalJobId,
        num_subjects: Math.max(1, parseInt(rawNumSubjects, 10) || 100),
        inject_discrepancies: true,
        output_format: outputFormat,
        discrepancy_config: discrepancyConfig,
        use_ai: false,
        use_ai_patterns: false,
        generation_mode: selectedMode === 'protocol' ? 'protocol' : selectedMode === 'therapeutic_area' ? 'therapeutic_area' : 'standard',
      };

      // Add protocol/therapeutic area-specific fields
      if (selectedMode === 'protocol' && protocolData) {
        requestBody.use_protocol_generation = true;
        // Apply user-edited dataset names before sending to backend
        const applyDatasetNameEdits = (data) => {
          if (!data || Object.keys(protocolDatasetNameEdits).length === 0) return data;
          const edits = protocolDatasetNameEdits;
          const out = { ...data };
          if (data.protocol_datasets_display && data.protocol_datasets_display.length > 0) {
            out.protocol_datasets_display = data.protocol_datasets_display.map(row => ({
              ...row,
              protocol_name: (edits[row.protocol_name] !== undefined && edits[row.protocol_name] !== '') ? edits[row.protocol_name] : row.protocol_name
            }));
          }
          if (data.dataset_to_catalog_mapping && typeof data.dataset_to_catalog_mapping === 'object') {
            const newMapping = {};
            Object.entries(data.dataset_to_catalog_mapping).forEach(([origName, code]) => {
              const name = (edits[origName] !== undefined && edits[origName] !== '') ? edits[origName] : origName;
              newMapping[name] = code;
            });
            out.dataset_to_catalog_mapping = newMapping;
          }
          if (data.datasets_from_protocol && Array.isArray(data.datasets_from_protocol)) {
            out.datasets_from_protocol = data.datasets_from_protocol.map(orig => (edits[orig] !== undefined && edits[orig] !== '') ? edits[orig] : orig);
          }
          if (data.dataset_visit_mapping && typeof data.dataset_visit_mapping === 'object') {
            const newVisitMapping = {};
            Object.entries(data.dataset_visit_mapping).forEach(([origName, visits]) => {
              const name = (edits[origName] !== undefined && edits[origName] !== '') ? edits[origName] : origName;
              newVisitMapping[name] = visits;
            });
            out.dataset_visit_mapping = newVisitMapping;
          }
          return out;
        };
        requestBody.protocol_data = applyDatasetNameEdits(protocolData);
        requestBody.selected_datasets = [...new Set([...selectedEDCDatasets, ...selectedNonEDCDatasets, ...(customDatasets || []).map(c => c.code)])];
        requestBody.selected_non_edc_sources = selectedNonEDCSources; // Pass selected non-EDC sources
        requestBody.records_per_dataset = generationConfig.records_per_dataset;
        requestBody.unplanned_visit_pct = generationConfig.unplanned_visit_pct / 100; // Convert to decimal
        requestBody.domain_knobs = generationConfig.domain_knobs || {};
        requestBody.sv_attendance_pct = generationConfig.sv_attendance_pct != null ? Number(generationConfig.sv_attendance_pct) : 1;
        if (customDatasets && customDatasets.length > 0) requestBody.custom_datasets = customDatasets;
      } else if (selectedMode === 'therapeutic_area' && selectedTherapeuticArea) {
        const numVisits = Number(taConfig.num_visits) || 5;
        const daysBetweenVisits = Number(taConfig.days_between_visits) || 28;
        const maleRatio = (taConfig.male_ratio !== '' && taConfig.male_ratio != null) ? Number(taConfig.male_ratio) : 0.5;
        const ageMin = Number(taConfig.age_min) || 18;
        const ageMax = Number(taConfig.age_max) || 75;
        // Build visit schedule based on num_visits and days_between_visits
        const visit_schedule = [];
        
        if (numVisits >= 1) {
          visit_schedule.push({ name: 'Screening', day: -14, window: 7 });
        }
        if (numVisits >= 2) {
          visit_schedule.push({ name: 'Baseline', day: 0, window: 3 });
        }
        const treatment_visits = numVisits - 2;
        for (let i = 1; i <= treatment_visits; i++) {
          const visit_day = i * daysBetweenVisits;
          const visit_name = (i === treatment_visits && treatment_visits > 0) ? 'End of Study' : `Visit ${i + 1}`;
          visit_schedule.push({
            name: visit_name,
            day: visit_day,
            window: daysBetweenVisits > 7 ? 7 : 3
          });
        }
        
        requestBody.use_protocol_generation = true;
        requestBody.protocol_data = {
          therapeutic_area: selectedTherapeuticArea,
          protocol_number: `TA-${selectedTherapeuticArea}-${Date.now()}`,
          study_title: `${selectedTherapeuticArea} Clinical Trial`,
          phase: 'Phase 2',
          sample_size_from_protocol: generationConfig.num_subjects || 100,
          visit_schedule: visit_schedule,
          eligibility: {
            age_min: ageMin,
            age_max: ageMax,
            gender: 'Both'
          },
          demographics_knobs: {
            male_ratio: maleRatio,
            age_min: ageMin,
            age_max: ageMax
          }
        };
        requestBody.selected_datasets = [...new Set([...selectedEDCDatasets, ...selectedNonEDCDatasets, ...(customDatasets || []).map(c => c.code)])];
        requestBody.selected_non_edc_sources = selectedNonEDCSources; // Pass selected non-EDC sources
        requestBody.records_per_dataset = generationConfig.records_per_dataset;
        requestBody.unplanned_visit_pct = generationConfig.unplanned_visit_pct / 100; // Convert to decimal
        requestBody.domain_knobs = generationConfig.domain_knobs || {};
        requestBody.sv_attendance_pct = generationConfig.sv_attendance_pct != null ? Number(generationConfig.sv_attendance_pct) : 1;
        if (customDatasets && customDatasets.length > 0) requestBody.custom_datasets = customDatasets;
        if (variableMetadata && Object.keys(variableMetadata).length > 0) {
          requestBody.variable_metadata = variableMetadata;
        }
      } else {
        requestBody.rows_per_domain = volumeConfig.domain_rows || {};
        requestBody.selected_files = selectedFiles;
      }

      const response = await fetch(`${API_URL}/api/generate`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(requestBody)
      });

      if (!response.ok) {
        const errorData = await response.json().catch(() => ({ detail: 'Unknown error' }));
        throw new Error(errorData.detail || `HTTP error! status: ${response.status}`);
      }

      const data = await response.json();
      console.log('Generation started:', data);
      
    } catch (error) {
      console.error('Generation failed:', error);
      alert('Generation failed: ' + error.message);
      setCurrentStep(3);  // Go back to discrepancy config
    }
  };

  const handleDownload = async (fileType) => {
    try {
      const response = await fetch(`${API_URL}/api/download/${jobId}/${fileType}`);
      if (!response.ok) {
        throw new Error(`HTTP error! status: ${response.status}`);
      }
      const blob = await response.blob();
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `Synthetic_${fileType}_data.zip`;
      document.body.appendChild(a);
      a.click();
      window.URL.revokeObjectURL(url);
      document.body.removeChild(a);
    } catch (error) {
      alert('Download failed: ' + error.message);
    }
  };

  const handleDownloadDiscrepancyReport = async (jobIdParam = null) => {
    try {
      const activeJobId = jobIdParam || jobId || alsJobId;
      if (!activeJobId) {
        alert('No job ID found. Please generate data first.');
        return;
      }
      
      const response = await fetch(`${API_URL}/api/download-discrepancy-report/${activeJobId}`);
      if (!response.ok) {
        if (response.status === 404) {
          alert('Discrepancy report not found. Make sure discrepancies were injected during generation.');
          return;
        }
        throw new Error(`HTTP error! status: ${response.status}`);
      }
      const blob = await response.blob();
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `DISCREPANCY_REPORT_${activeJobId}.xlsx`;
      document.body.appendChild(a);
      a.click();
      window.URL.revokeObjectURL(url);
      document.body.removeChild(a);
    } catch (error) {
      alert('Download failed: ' + error.message);
    }
  };

  // eslint-disable-next-line no-unused-vars -- Error Summary button removed from UI for now; handler kept for re-use
  const handleDownloadErrorSummary = async () => {
    try {
      const activeJobId = jobId || alsJobId;
      if (!activeJobId) {
        alert('No job ID found. Please generate data first.');
        return;
      }
      const response = await fetch(`${API_URL}/api/download-error-summary/${activeJobId}`);
      if (!response.ok) {
        if (response.status === 404) {
          alert('Error Summary file not found. It is generated when using the new discrepancy engine.');
          return;
        }
        throw new Error(`HTTP error! status: ${response.status}`);
      }
      const blob = await response.blob();
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `ErrorSummary_${activeJobId}.xlsx`;
      document.body.appendChild(a);
      a.click();
      window.URL.revokeObjectURL(url);
      document.body.removeChild(a);
    } catch (error) {
      alert('Download failed: ' + error.message);
    }
  };

  const openPreview = (type, fileItem, jobIdOverride = null) => {
    const jid = jobIdOverride ?? selectedResultsJobId;
    if (!jid || !fileItem?.relative_path) return;
    setPreviewModal(prev => ({ ...prev, open: true, loading: true, fileName: fileItem.name }));
    api.getJobPreview(jid, type, fileItem.relative_path, 100)
      .then(data => {
        setPreviewModal({
          open: true,
          loading: false,
          columns: data.columns || [],
          rows: data.rows || [],
          fileName: data.file || fileItem.name,
          rowCount: data.row_count,
        });
      })
      .catch(() => {
        setPreviewModal(prev => ({ ...prev, loading: false }));
        alert('Failed to load preview.');
      });
  };

  const openInlinePreview = (jobIdForPreview, type, fileItem) => {
    if (!jobIdForPreview || !fileItem?.relative_path) return;
    setSelectedFilePreview({ type, file: fileItem });
    setInlinePreviewData({ loading: true, fileName: fileItem.name });
    api.getJobPreview(jobIdForPreview, type, fileItem.relative_path, 100)
      .then(data => {
        setInlinePreviewData({
          loading: false,
          columns: data.columns || [],
          rows: data.rows || [],
          fileName: data.file || fileItem.name,
        });
      })
      .catch(() => {
        setInlinePreviewData(prev => prev ? { ...prev, loading: false } : null);
        alert('Failed to load preview.');
      });
  };

  const applyPreset = (preset) => {
    if (!taxonomy || !taxonomy.categories) return;
    
    const presets = {
      none: 0,
      conservative: 0.5,
      moderate: 1.0,
      aggressive: 1.5,
      stress: 2.0
    };
    
    const multiplier = presets[preset];
    if (multiplier === undefined) return;
    const newConfig = { ...discrepancyConfig };
    
    taxonomy.categories.forEach(category => {
      const subcats = category.subcategories && Array.isArray(category.subcategories) && category.subcategories.length > 0
        ? category.subcategories
        : (category.checks && Array.isArray(category.checks)
          ? [{ id: 'checks', name: 'Checks', checks: category.checks }]
          : []);
      if (subcats.length === 0) return;

      if (!newConfig[category.id]) {
        newConfig[category.id] = { enabled: true, subcategories: {} };
      }
      subcats.forEach(subcategory => {
        const checks = subcategory.checks && Array.isArray(subcategory.checks) ? subcategory.checks : [];
        if (!newConfig[category.id].subcategories[subcategory.id]) {
          newConfig[category.id].subcategories[subcategory.id] = { enabled: true, checks: {} };
        }
        checks.forEach(check => {
          if (!newConfig[category.id].subcategories[subcategory.id].checks[check.id]) {
            newConfig[category.id].subcategories[subcategory.id].checks[check.id] = {
              enabled: true,
              percentage: check.default_pct ?? 0
            };
          }
          newConfig[category.id].subcategories[subcategory.id].checks[check.id].percentage =
            (check.default_pct ?? 0) * multiplier;
        });
      });
    });
    setDiscrepancyConfig(newConfig);
  };

  const toggleCategory = (categoryId) => {
    setDiscrepancyConfig(prev => {
      const currentCategory = prev[categoryId] || { enabled: false, subcategories: {} };
      return {
        ...prev,
        [categoryId]: {
          ...currentCategory,
          enabled: !currentCategory.enabled
        }
      };
    });
  };

  const updateCheckPercentage = (categoryId, subcategoryId, checkId, percentage) => {
    setDiscrepancyConfig(prev => {
      const currentCategory = prev[categoryId] || { enabled: false, subcategories: {} };
      const currentSubcategory = currentCategory.subcategories?.[subcategoryId] || { enabled: false, checks: {} };
      const currentCheck = currentSubcategory.checks?.[checkId] || { enabled: false, percentage: 0 };
      
      return {
        ...prev,
        [categoryId]: {
          ...currentCategory,
          subcategories: {
            ...currentCategory.subcategories,
            [subcategoryId]: {
              ...currentSubcategory,
              checks: {
                ...currentSubcategory.checks,
                [checkId]: {
                  ...currentCheck,
                  percentage: parseFloat(percentage)
                }
              }
            }
          }
        }
      };
    });
  };

  const calculateTotalDiscrepancies = () => {
    if (!taxonomy || !taxonomy.categories) return 0;
    
    let total = 0;
    taxonomy.categories.forEach(category => {
      if (discrepancyConfig[category.id]?.enabled) {
        if (category.subcategories && Array.isArray(category.subcategories)) {
          category.subcategories.forEach(subcategory => {
            if (discrepancyConfig[category.id].subcategories[subcategory.id]?.enabled) {
              if (subcategory.checks && Array.isArray(subcategory.checks)) {
                subcategory.checks.forEach(check => {
                  const checkConfig = discrepancyConfig[category.id].subcategories[subcategory.id].checks[check.id];
                  if (checkConfig?.enabled) {
                    total += (checkConfig.percentage || 0);
                  }
                });
              }
            }
          });
        }
      }
    });
    
    return Math.round(total);
  };

  const handleModeSelection = (mode) => {
    setSelectedMode(mode);
    setCurrentStep(1);
    setCustomDatasets([]); // do not carry over custom datasets when starting a new mode
  };

  const handleBackToSelection = () => {
    if (window.confirm('Are you sure you want to go back to the selection screen? This will reset your current progress.')) {
      setCurrentStep(0);
      setSelectedMode(null);
      setJobId(null);
      setDomains({});
      setFileInfo([]);
      setSelectedFiles([]);
      setCustomDatasets([]);
      setVolumeConfig({
        num_subjects: 100,
        domain_rows: {}
      });
      setDiscrepancyConfig({});
      setJobStatus(null);
      setUploading(false);
      setProtocolData(null);
      setProtocolJobId(null);
      setEditingProtocol(false);
      setAvailableDatasets(null);
      setSelectedEDCDatasets([]);
      setSelectedNonEDCDatasets([]);
      setSelectedTherapeuticArea(null);
      setGenerationConfig({
        num_subjects: 100,
        unplanned_visit_pct: 10,
        records_per_dataset: {}
      });
    }
  };

  const generationModes = [
    {
      id: 'protocol',
      title: 'Protocol',
      description: 'Upload a clinical trial protocol document. The system will extract study design, endpoints, inclusion/exclusion criteria, and generate raw clinical trial data based on the protocol specifications.',
      icon: '📄'
    },
    {
      id: 'therapeutic_area',
      title: 'Therapeutic Area',
      description: 'Select a therapeutic area (e.g., Oncology, Cardiology, Neurology). The system will use predefined templates and domain structures specific to that therapeutic area to generate appropriate clinical trial data.',
      icon: '💊'
    },
    {
      id: 'als',
      title: 'ALS',
      description: 'Generate synthetic clinical trial data using an Architect loader spreadsheet (ALS) template. Upload an ALS template file that defines the study structure, forms, fields, and data collection requirements. The system will parse the template and generate realistic raw datasets based on the architect loader spreadsheet.',
      icon: '📐'
    },
    {
      id: 'sample_data',
      title: 'Sample Data',
      description: 'Upload sample SDTM datasets (CSV, Excel, Parquet, JSON, or ZIP). The system will learn patterns from your sample data and generate synthetic datasets that preserve relationships and statistical properties.',
      icon: '📊'
    }
  ];

  return (
    <div className="app">
      {backendError && (
        <div style={{ padding: '12px 16px', background: '#fef2f2', borderBottom: '2px solid #dc2626', color: '#991b1b', fontSize: '14px' }}>
          {backendError}
        </div>
      )}
      <header className="app-header">
        <span className="app-header-brand-text">Hexaware Life Sciences</span>
        <div className="app-header-main">
          <h1>Welcome to SDG.ai</h1>
          <p>Generate realistic clinical trial data with configurable discrepancies</p>
        </div>
        <nav style={{ display: 'flex', gap: '0.5rem', marginTop: '0.75rem', justifyContent: 'center', flexWrap: 'wrap' }}>
          <button
            type="button"
            onClick={() => setMainPage('home')}
            style={{
              padding: '0.5rem 1.25rem',
              fontSize: '0.95rem',
              fontWeight: mainPage === 'home' ? 600 : 400,
              background: mainPage === 'home' ? '#3C2DDA' : 'transparent',
              color: mainPage === 'home' ? '#fff' : '#333',
              border: `1px solid ${mainPage === 'home' ? '#3C2DDA' : '#ddd'}`,
              borderRadius: '8px',
              cursor: 'pointer',
            }}
          >
            Home
          </button>
          <button
            type="button"
            onClick={() => {
              setMainPage('datasets');
              api.getGenerations().then(list => setHomeStoredGenerations(Array.isArray(list) ? list : [])).catch(() => setHomeStoredGenerations([]));
            }}
            style={{
              padding: '0.5rem 1.25rem',
              fontSize: '0.95rem',
              fontWeight: mainPage === 'datasets' ? 600 : 400,
              background: mainPage === 'datasets' ? '#3C2DDA' : 'transparent',
              color: mainPage === 'datasets' ? '#fff' : '#333',
              border: `1px solid ${mainPage === 'datasets' ? '#3C2DDA' : '#ddd'}`,
              borderRadius: '8px',
              cursor: 'pointer',
            }}
          >
            Datasets
          </button>
        </nav>
      </header>

      {mainPage === 'datasets' && (
        <div className="content" style={{ padding: '1.5rem 2rem', maxWidth: '1400px', margin: '0 auto' }}>
          <h2 style={{ marginBottom: '1rem', color: '#333' }}>Datasets</h2>
          <p style={{ color: '#6b7280', marginBottom: '1.25rem', fontSize: '0.95rem' }}>
            Select a stored generation (by mode and date) to view datasets, preview, or download.
          </p>
          {homeStoredGenerations.length === 0 ? (
            <p style={{ color: '#6b7280' }}>No stored generations yet. Generate data from Home first.</p>
          ) : (
            <>
              <div style={{ marginBottom: '1rem' }}>
                <label style={{ display: 'block', marginBottom: '0.35rem', fontSize: '0.9rem', fontWeight: 500 }}>Stored generations (mode)</label>
                <select
                  value={homeViewJobId || ''}
                  onChange={(e) => {
                    const id = e.target.value;
                    setHomeViewJobId(id || null);
                    setSelectedFilePreview(null);
                    setInlinePreviewData(null);
                  }}
                  style={{ minWidth: '360px', padding: '0.5rem 0.75rem', fontSize: '0.95rem', border: '1px solid #ddd', borderRadius: '8px' }}
                >
                  <option value="">Select a run…</option>
                  {homeStoredGenerations.map((g) => (
                    <option key={g.job_id} value={g.job_id}>
                      {new Date(g.created_at).toLocaleString()} – {g.mode === 'therapeutic_area' ? 'Therapeutic Area' : (g.mode || 'standard')} – {g.total_files} file(s)
                    </option>
                  ))}
                </select>
              </div>
              {homeViewJobId && (
                <>
                  <div style={{ display: 'flex', gap: '0.75rem', marginBottom: '1.25rem', flexWrap: 'wrap' }}>
                    <button
                      className="primary"
                      onClick={async () => {
                        try {
                          const isAls = homeStoredGenerations.find(g => g.job_id === homeViewJobId)?.mode === 'als';
                          const url = isAls ? `${API_URL}/api/download-als-data/${homeViewJobId}?type=clean` : `${API_URL}/api/download/${homeViewJobId}/clean`;
                          const res = await fetch(url);
                          if (!res.ok) throw new Error(res.statusText);
                          const blob = await res.blob();
                          const a = document.createElement('a');
                          a.href = window.URL.createObjectURL(blob);
                          a.download = isAls ? `ALS_DATA_CLEAN_${homeViewJobId}.zip` : `Synthetic_clean_data.zip`;
                          a.click();
                          window.URL.revokeObjectURL(a.href);
                        } catch (err) {
                          alert('Download failed: ' + (err.message || err));
                        }
                      }}
                    >
                      Download Clean (ZIP)
                    </button>
                    <button
                      className="primary"
                      onClick={async () => {
                        try {
                          const isAls = homeStoredGenerations.find(g => g.job_id === homeViewJobId)?.mode === 'als';
                          const url = isAls ? `${API_URL}/api/download-als-data/${homeViewJobId}?type=discrepant` : `${API_URL}/api/download/${homeViewJobId}/discrepant`;
                          const res = await fetch(url);
                          if (!res.ok) throw new Error(res.statusText);
                          const blob = await res.blob();
                          const a = document.createElement('a');
                          a.href = window.URL.createObjectURL(blob);
                          a.download = isAls ? `ALS_DATA_DISCREPANT_${homeViewJobId}.zip` : `Synthetic_discrepant_data.zip`;
                          a.click();
                          window.URL.revokeObjectURL(a.href);
                        } catch (err) {
                          alert('Download failed: ' + (err.message || err));
                        }
                      }}
                    >
                      Download Discrepant (ZIP)
                    </button>
                  </div>
                  <div style={{ border: '1px solid #e5e7eb', borderRadius: '12px', overflow: 'hidden', background: '#fff' }}>
                    <div style={{ display: 'flex', borderBottom: '1px solid #e5e7eb' }}>
                      <button
                        type="button"
                        onClick={() => { setDatasetsTab('clean'); setSelectedFilePreview(null); setInlinePreviewData(null); }}
                        style={{
                          padding: '0.75rem 1.25rem',
                          fontSize: '0.95rem',
                          fontWeight: datasetsTab === 'clean' ? 600 : 400,
                          background: datasetsTab === 'clean' ? '#f0f4ff' : 'transparent',
                          color: datasetsTab === 'clean' ? '#3C2DDA' : '#6b7280',
                          border: 'none',
                          borderBottom: datasetsTab === 'clean' ? '2px solid #3C2DDA' : '2px solid transparent',
                          cursor: 'pointer',
                        }}
                      >
                        Clean data
                      </button>
                      <button
                        type="button"
                        onClick={() => { setDatasetsTab('discrepant'); setSelectedFilePreview(null); setInlinePreviewData(null); }}
                        style={{
                          padding: '0.75rem 1.25rem',
                          fontSize: '0.95rem',
                          fontWeight: datasetsTab === 'discrepant' ? 600 : 400,
                          background: datasetsTab === 'discrepant' ? '#f0f4ff' : 'transparent',
                          color: datasetsTab === 'discrepant' ? '#3C2DDA' : '#6b7280',
                          border: 'none',
                          borderBottom: datasetsTab === 'discrepant' ? '2px solid #3C2DDA' : '2px solid transparent',
                          cursor: 'pointer',
                        }}
                      >
                        Discrepant data
                      </button>
                    </div>
                    <div style={{ display: 'flex', minHeight: '400px' }}>
                      <div style={{ width: '280px', borderRight: '1px solid #e5e7eb', padding: '0.75rem', overflowY: 'auto' }}>
                        <h4 style={{ margin: '0 0 0.5rem 0', fontSize: '0.9rem', color: '#374151' }}>
                          {datasetsTab === 'clean' ? 'Clean' : 'Discrepant'} datasets
                        </h4>
                        {homeViewJobFiles.clean.length === 0 && homeViewJobFiles.discrepant.length === 0 ? (
                          <p style={{ fontSize: '0.85rem', color: '#6b7280' }}>Loading…</p>
                        ) : (
                          <ul style={{ listStyle: 'none', padding: 0, margin: 0 }}>
                            {(datasetsTab === 'clean' ? homeViewJobFiles.clean : homeViewJobFiles.discrepant).map((f, i) => (
                              <li key={i}>
                                <button
                                  type="button"
                                  onClick={() => openInlinePreview(homeViewJobId, datasetsTab, f)}
                                  style={{
                                    width: '100%',
                                    textAlign: 'left',
                                    padding: '0.5rem 0.6rem',
                                    fontSize: '0.9rem',
                                    border: 'none',
                                    borderRadius: '6px',
                                    background: selectedFilePreview?.file?.relative_path === f.relative_path ? '#e0e7ff' : 'transparent',
                                    color: selectedFilePreview?.file?.relative_path === f.relative_path ? '#3C2DDA' : '#333',
                                    cursor: 'pointer',
                                  }}
                                >
                                  {f.name}
                                </button>
                              </li>
                            ))}
                          </ul>
                        )}
                      </div>
                      <div style={{ flex: 1, padding: '1rem', overflow: 'auto', background: '#f9fafb' }}>
                        {!selectedFilePreview ? (
                          <p style={{ color: '#6b7280', fontSize: '0.9rem' }}>Click a dataset to preview (first 100 rows).</p>
                        ) : inlinePreviewData?.loading ? (
                          <p style={{ color: '#6b7280' }}>Loading…</p>
                        ) : inlinePreviewData ? (
                          <>
                            <p style={{ fontSize: '0.85rem', color: '#6b7280', marginBottom: '0.5rem' }}>
                              {inlinePreviewData.fileName} – first {inlinePreviewData.rows?.length || 0} rows
                            </p>
                            <div style={{ overflow: 'auto', maxHeight: '70vh' }}>
                              <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: '0.85rem', background: '#fff' }}>
                                <thead>
                                  <tr>
                                    {(inlinePreviewData.columns || []).map((col, i) => (
                                      <th key={i} style={{ border: '1px solid #e5e7eb', padding: '0.4rem 0.5rem', textAlign: 'left', background: '#f3f4f6' }}>{col}</th>
                                    ))}
                                  </tr>
                                </thead>
                                <tbody>
                                  {(inlinePreviewData.rows || []).map((row, ri) => (
                                    <tr key={ri}>
                                      {(inlinePreviewData.columns || []).map((col, ci) => (
                                        <td key={ci} style={{ border: '1px solid #e5e7eb', padding: '0.4rem 0.5rem' }}>{String(row[col] ?? '')}</td>
                                      ))}
                                    </tr>
                                  ))}
                                </tbody>
                              </table>
                            </div>
                          </>
                        ) : null}
                      </div>
                    </div>
                  </div>
                </>
              )}
            </>
          )}
        </div>
      )}

      {mainPage === 'home' && currentStep === 0 && (
        <div className="content">
          <div className="step-content select-method-wrap">
            <header className="select-method-header">
              <h2 className="select-method-title">Select Generation Method</h2>
              <p className="select-method-subtitle">
                Choose how you would like to generate synthetic clinical trial data
              </p>
            </header>
            <div className="select-method-grid" role="list">
              {generationModes.map((mode) => (
                <div
                  key={mode.id}
                  role="listitem"
                  tabIndex={0}
                  className="select-method-card"
                  onClick={() => handleModeSelection(mode.id)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' || e.key === ' ') {
                      e.preventDefault();
                      handleModeSelection(mode.id);
                    }
                  }}
                  aria-label={`Select ${mode.title}: ${mode.description}`}
                >
                  <div className="select-method-icon-badge" aria-hidden="true">
                    {mode.icon}
                  </div>
                  <h3 className="select-method-card-title">{mode.title}</h3>
                  <p className="select-method-card-desc">{mode.description}</p>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {mainPage === 'home' && currentStep > 0 && (
        <>
          {/* Protocol Info Banner */}
          {selectedMode === 'protocol' && protocolData && (
            <div style={{
              background: 'linear-gradient(135deg, #3C2DDA 0%, #040D43 100%)',
              color: 'white',
              padding: '1rem 2rem',
              marginBottom: '1rem',
              borderRadius: '0 0 8px 8px',
              boxShadow: '0 2px 8px rgba(0,0,0,0.1)'
            }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '1rem' }}>
                <div>
                  {protocolData.protocol_number && (
                    <div style={{ fontSize: '1.1rem', fontWeight: 'bold', marginBottom: '0.25rem' }}>
                      Protocol: {protocolData.protocol_number}
                    </div>
                  )}
                  {protocolData.therapeutic_area && (
                    <div style={{ fontSize: '0.95rem', opacity: 0.9 }}>
                      Therapeutic Area: {protocolData.therapeutic_area}
                    </div>
                  )}
                </div>
                <div style={{ fontSize: '0.85rem', opacity: 0.8 }}>
                  {protocolData.study_title && (
                    <div style={{ maxWidth: '500px', textOverflow: 'ellipsis', overflow: 'hidden', whiteSpace: 'nowrap' }}>
                      {protocolData.study_title}
                    </div>
                  )}
                </div>
              </div>
            </div>
          )}
          
          <div style={{ 
            padding: '0 2rem', 
            marginBottom: '1rem',
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center'
          }}>
            <button
              onClick={handleBackToSelection}
              style={{
                padding: '0.5rem 1rem',
                background: '#f0f0f0',
                color: '#6b7280',
                border: '1px solid #ddd',
                borderRadius: '6px',
                cursor: 'pointer',
                fontSize: '0.9rem',
                display: 'flex',
                alignItems: 'center',
                gap: '0.5rem'
              }}
              title="Go back to mode selection"
            >
              ← Back to Selection
            </button>
            <div style={{ 
              fontSize: '0.9rem', 
              color: '#6b7280',
              padding: '0.5rem 1rem',
              background: '#f0f4ff',
              borderRadius: '6px',
              border: '1px solid #3C2DDA'
            }}>
              Mode: <strong>{generationModes.find(m => m.id === selectedMode)?.title || selectedMode}</strong>
            </div>
          </div>
          {/* Protocol flow: parse first → show in UI → configure datasets & discrepancies → then generate */}
          {selectedMode === 'protocol' && (
            <p style={{ fontSize: '0.9rem', color: '#6b7280', marginBottom: '0.75rem', maxWidth: '720px' }}>
              Parse the protocol to see extracted data below. Configure datasets and discrepancy options. Data is generated only when you click <strong>Generate</strong> in step 4.
            </p>
          )}
          <div className="progress-bar">
            {[1, 2, 3, 4, 5].map(step => (
              <div 
                key={step} 
                className={`progress-step ${(currentStep >= step || (currentStep === 1.5 && step === 2)) ? 'active' : ''}`}
              >
                <div className="step-number">{step}</div>
                <div className="step-label">
                  {step === 1 && (selectedMode === 'protocol' ? 'Parse & view' : 'Upload')}
                  {step === 2 && (selectedMode === 'protocol' ? 'Configure datasets' : 'Configure')}
                  {step === 3 && 'Discrepancies'}
                  {step === 4 && 'Generate'}
                  {step === 5 && 'Download'}
                </div>
              </div>
            ))}
          </div>

          <div className="content">
            {/* Step 1: Parse protocol (no generation) - show result in UI */}
            {currentStep === 1 && selectedMode === 'protocol' && (
              <div className="step-content">
                {!editingProtocol ? (
                  <>
                    <h2 className="step-title">Step 1: Parse Protocol</h2>
                    <p>Upload your protocol document. It will be parsed and shown below—no data is generated until you click Generate in step 4.</p>
                    <div className="upload-area">
                      <input
                        type="file"
                        id="protocol-upload"
                        accept=".pdf,.docx,.doc,.txt"
                        onChange={handleProtocolUpload}
                        disabled={uploading}
                      />
                      <label htmlFor="protocol-upload" className="upload-button">
                        {uploading ? 'Parsing Protocol...' : 'Choose Protocol Document'}
                      </label>
                      <p className="upload-hint">
                        Supports: PDF, Word (.docx, .doc), or Text (.txt) files
                      </p>
                    </div>
                    <div className="button-group" style={{ marginTop: '2rem', display: 'flex', gap: '1rem', justifyContent: 'flex-end' }}>
                      <button onClick={handleBackToSelection} style={{ background: '#f0f0f0', color: '#6b7280' }}>
                        ↶ Back to Selection
                      </button>
                    </div>
                  </>
                ) : (
                  <>
                    <h2>Step 1: Parsed Protocol (review & edit)</h2>
                    <p style={{ fontSize: '1.1rem', color: '#6b7280', marginBottom: '0.5rem' }}>
                      The protocol has been parsed and is shown below. No data has been generated yet.
                    </p>
                    <p style={{ fontSize: '0.95rem', color: '#6b7280', marginBottom: '1.5rem' }}>
                      Review or edit the fields below, then click <strong>Continue to dataset configuration</strong> to choose which datasets to generate and set discrepancy options. Generation runs only when you click Generate in step 4.
                    </p>
                    
                    <div style={{ 
                      background: '#f9f9f9', 
                      border: '1px solid #ddd', 
                      borderRadius: '8px', 
                      padding: '2rem',
                      marginTop: '1rem'
                    }}>
                      <h3 className="section-title" style={{ marginTop: 0, marginBottom: '1.5rem' }}>Edit Protocol Details</h3>
                      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(300px, 1fr))', gap: '1.5rem' }}>
                        <div className="config-section">
                          <label>Protocol Number</label>
                          <input
                            type="text"
                            value={protocolData?.protocol_number || ''}
                            onChange={(e) => setProtocolData({...protocolData, protocol_number: e.target.value})}
                            style={{ width: '100%', padding: '0.75rem', fontSize: '1rem', border: '1px solid #ddd', borderRadius: '6px' }}
                            placeholder="Not found"
                          />
                        </div>

                        <div className="config-section">
                          <label>Study Title</label>
                          <textarea
                            value={protocolData?.study_title || ''}
                            onChange={(e) => setProtocolData({...protocolData, study_title: e.target.value})}
                            style={{ width: '100%', padding: '0.75rem', fontSize: '1rem', border: '1px solid #ddd', borderRadius: '6px', minHeight: '80px' }}
                            placeholder="Not found"
                          />
                        </div>

                        <div className="config-section">
                          <label>Therapeutic Area</label>
                          <select
                            value={protocolData?.therapeutic_area || ''}
                            onChange={(e) => setProtocolData({...protocolData, therapeutic_area: e.target.value})}
                            style={{ width: '100%', padding: '0.75rem', fontSize: '1rem', border: '1px solid #ddd', borderRadius: '6px' }}
                          >
                            <option value="">Select or enter below</option>
                            <option value="Oncology">Oncology</option>
                            <option value="Neurology">Neurology</option>
                            <option value="Cardiology">Cardiology</option>
                            <option value="Infectious Diseases">Infectious Diseases</option>
                            <option value="Respiratory">Respiratory</option>
                            <option value="Endocrinology">Endocrinology</option>
                            <option value="Rheumatology">Rheumatology</option>
                            <option value="Gastroenterology">Gastroenterology</option>
                            <option value="Nephrology">Nephrology</option>
                            <option value="Hematology">Hematology</option>
                          </select>
                          <input
                            type="text"
                            value={protocolData?.therapeutic_area && !['Oncology', 'Neurology', 'Cardiology', 'Infectious Diseases', 'Respiratory', 'Endocrinology', 'Rheumatology', 'Gastroenterology', 'Nephrology', 'Hematology'].includes(protocolData.therapeutic_area) ? protocolData.therapeutic_area : ''}
                            onChange={(e) => setProtocolData({...protocolData, therapeutic_area: e.target.value})}
                            style={{ width: '100%', padding: '0.75rem', fontSize: '1rem', border: '1px solid #ddd', borderRadius: '6px', marginTop: '0.5rem' }}
                            placeholder="Or enter custom therapeutic area"
                          />
                        </div>

                        <div className="config-section">
                          <label>Indication</label>
                          <input
                            type="text"
                            value={protocolData?.indication || ''}
                            onChange={(e) => setProtocolData({...protocolData, indication: e.target.value})}
                            style={{ width: '100%', padding: '0.75rem', fontSize: '1rem', border: '1px solid #ddd', borderRadius: '6px' }}
                            placeholder="Not found"
                          />
                        </div>

                        <div className="config-section">
                          <label>Phase</label>
                          <input
                            type="text"
                            value={protocolData?.phase || ''}
                            onChange={(e) => setProtocolData({...protocolData, phase: e.target.value})}
                            style={{ width: '100%', padding: '0.75rem', fontSize: '1rem', border: '1px solid #ddd', borderRadius: '6px' }}
                            placeholder="e.g., Phase 2"
                          />
                        </div>

                        <div className="config-section">
                          <label>Sample Size (from protocol)</label>
                          <input
                            type="number"
                            value={protocolData?.sample_size_from_protocol || ''}
                            onChange={(e) => setProtocolData({...protocolData, sample_size_from_protocol: parseInt(e.target.value) || null})}
                            style={{ width: '100%', padding: '0.75rem', fontSize: '1rem', border: '1px solid #ddd', borderRadius: '6px' }}
                            placeholder="Not found"
                            min="1"
                          />
                        </div>

                        <div className="config-section">
                          <label>Number of visits</label>
                          <input
                            type="number"
                            value={protocolData?.num_scheduled_visits ?? ''}
                            onChange={(e) => setProtocolData({...protocolData, num_scheduled_visits: e.target.value === '' ? null : parseInt(e.target.value)})}
                            style={{ width: '100%', padding: '0.75rem', fontSize: '1rem', border: '1px solid #ddd', borderRadius: '6px' }}
                            placeholder="From protocol"
                            min="0"
                          />
                        </div>
                      </div>

                      {/* All datasets from protocol (full list after parse); mapping + visits when available */}
                      {((protocolData?.datasets_from_protocol?.length > 0) || (protocolData?.dataset_to_catalog_mapping && Object.keys(protocolData.dataset_to_catalog_mapping).length > 0)) && (
                        <div style={{ marginTop: '2rem', padding: '1rem', background: 'white', borderRadius: '6px', border: '1px solid #ddd' }}>
                          <h3 className="section-title" style={{ marginTop: 0, marginBottom: '1rem' }}>All datasets from protocol</h3>
                          <p style={{ fontSize: '0.9rem', color: '#6b7280', marginBottom: '1rem' }}>
                            Full list of datasets extracted from the protocol. You can edit any dataset name in the first column if the extraction is wrong. CDASH mapping and visits are shown when available. In Step 1.5 you will see only the <strong>mapped</strong> datasets to select for generation.
                          </p>
                          <div style={{ overflowX: 'auto', maxHeight: '400px', overflowY: 'auto' }}>
                            <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: '0.9rem' }}>
                              <thead>
                                <tr style={{ borderBottom: '2px solid #e5e7eb', background: '#f9fafb' }}>
                                  <th style={{ padding: '0.5rem 0.75rem', textAlign: 'left' }}>Protocol dataset</th>
                                  <th style={{ padding: '0.5rem 0.75rem', textAlign: 'left' }}>CDASH code</th>
                                  <th style={{ padding: '0.5rem 0.75rem', textAlign: 'left' }}>CDASH description</th>
                                  <th style={{ padding: '0.5rem 0.75rem', textAlign: 'left' }}>Visits</th>
                                </tr>
                              </thead>
                              <tbody>
                                {(() => {
                                  const displayList = protocolData?.protocol_datasets_display || [];
                                  const visitMapping = protocolData?.dataset_visit_mapping || {};
                                  if (displayList.length > 0) {
                                    return displayList.map((row, i) => {
                                      const originalName = row.protocol_name || '';
                                      const displayName = (protocolDatasetNameEdits[originalName] !== undefined && protocolDatasetNameEdits[originalName] !== '') ? protocolDatasetNameEdits[originalName] : originalName;
                                      return (
                                      <tr key={i} style={{ borderBottom: '1px solid #eee' }}>
                                        <td style={{ padding: '0.5rem 0.75rem' }}>
                                          <input
                                            type="text"
                                            value={displayName}
                                            onChange={(e) => setProtocolDatasetNameEdits(prev => ({ ...prev, [originalName]: e.target.value }))}
                                            placeholder="Dataset name"
                                            style={{ width: '100%', maxWidth: '280px', padding: '0.35rem 0.5rem', fontSize: '0.9rem', border: '1px solid #d1d5db', borderRadius: '4px' }}
                                            title="Edit extracted dataset name if incorrect"
                                          />
                                        </td>
                                        <td style={{ padding: '0.5rem 0.75rem' }}>
                                          {row.sdtm_code ? (
                                            <span style={{ background: '#dbeafe', color: '#1e40af', padding: '0.2rem 0.5rem', borderRadius: '4px', fontWeight: 600 }}>
                                              {row.sdtm_code}
                                            </span>
                                          ) : (
                                            <span style={{ color: '#9ca3af' }}>—</span>
                                          )}
                                        </td>
                                        <td style={{ padding: '0.5rem 0.75rem', color: '#4b5563' }}>{row.sdtm_full_name || '—'}</td>
                                        <td style={{ padding: '0.5rem 0.75rem', fontSize: '0.85rem' }}>
                                          {Array.isArray(row.visits) ? row.visits.join(', ') : (row.visits != null ? String(row.visits) : '—')}
                                        </td>
                                      </tr>
                                    );
                                    });
                                  }
                                  const mapping = protocolData?.dataset_to_catalog_mapping || {};
                                  const names = protocolData?.datasets_from_protocol && Array.isArray(protocolData.datasets_from_protocol)
                                    ? protocolData.datasets_from_protocol
                                    : Object.keys(mapping);
                                  const SDTM_NAMES = { AE: 'Adverse Events', AG: 'Procedure Agents', CE: 'Clinical Events', CM: 'Concomitant/Prior Medications', CO: 'Comments', CP: 'Cell Phenotype Findings', CV: 'Cardiovascular System Findings', DA: 'Drug Accountability', DD: 'Death Details', DM: 'Demographics', DS: 'Disposition', DV: 'Protocol Deviations', EC: 'Exposure as Collected', EG: 'ECG', EX: 'Exposure', FA: 'Findings About', GF: 'Genomics Findings', HO: 'Healthcare Encounters', IE: 'Inclusion/Exclusion Criteria', LB: 'Laboratory Test Results', MB: 'Microbiology Specimen', MH: 'Medical History', MI: 'Microscopic Findings', MK: 'Musculoskeletal System Findings', ML: 'Meal Data', MS: 'Microbiology Susceptibility', NV: 'Nervous System Findings', OE: 'Ophthalmic Examinations', PC: 'Pharmacokinetics Concentrations', PE: 'Physical Examination', PR: 'Procedures', RE: 'Respiratory System Findings', RP: 'Reproductive System Findings', RS: 'Disease Response', SA: 'Clinical and Adverse Events', SC: 'Subject Characteristics', SR: 'Skin Response', SU: 'Substance Use', TR: 'Tumor Results', TU: 'Tumor Identification', UR: 'Urinary System Findings', VS: 'Vital Signs' };
                                  return names.map((name, i) => {
                                    const key = (name || '').trim();
                                    const catalogCode = mapping[key] ?? mapping[name];
                                    const visits = visitMapping[key] ?? visitMapping[name];
                                    const displayName = (protocolDatasetNameEdits[key] !== undefined && protocolDatasetNameEdits[key] !== '') ? protocolDatasetNameEdits[key] : name;
                                    return (
                                      <tr key={i} style={{ borderBottom: '1px solid #eee' }}>
                                        <td style={{ padding: '0.5rem 0.75rem' }}>
                                          <input
                                            type="text"
                                            value={displayName}
                                            onChange={(e) => setProtocolDatasetNameEdits(prev => ({ ...prev, [key]: e.target.value }))}
                                            placeholder="Dataset name"
                                            style={{ width: '100%', maxWidth: '280px', padding: '0.35rem 0.5rem', fontSize: '0.9rem', border: '1px solid #d1d5db', borderRadius: '4px' }}
                                            title="Edit extracted dataset name if incorrect"
                                          />
                                        </td>
                                        <td style={{ padding: '0.5rem 0.75rem' }}>
                                          {catalogCode ? (
                                            <span style={{ background: '#dbeafe', color: '#1e40af', padding: '0.2rem 0.5rem', borderRadius: '4px', fontWeight: 600 }}>
                                              {catalogCode}
                                            </span>
                                          ) : (
                                            <span style={{ color: '#9ca3af' }}>—</span>
                                          )}
                                        </td>
                                        <td style={{ padding: '0.5rem 0.75rem', color: '#4b5563' }}>{catalogCode ? (SDTM_NAMES[catalogCode] || catalogCode) : '—'}</td>
                                        <td style={{ padding: '0.5rem 0.75rem', fontSize: '0.85rem' }}>
                                          {Array.isArray(visits) ? visits.join(', ') : (visits != null ? String(visits) : '—')}
                                        </td>
                                      </tr>
                                    );
                                  });
                                })()}
                              </tbody>
                            </table>
                          </div>
                        </div>
                      )}

                      {protocolData?.eligibility && (
                        <div style={{ marginTop: '2rem', padding: '1rem', background: 'white', borderRadius: '6px', border: '1px solid #ddd' }}>
                          <h3 className="section-title" style={{ marginTop: 0 }}>Eligibility Criteria</h3>
                          {protocolData.eligibility.age_min && protocolData.eligibility.age_max && (
                            <div style={{ marginBottom: '0.5rem' }}>
                              <strong>Age:</strong> {protocolData.eligibility.age_min} - {protocolData.eligibility.age_max} years
                            </div>
                          )}
                          {protocolData.eligibility.gender && (
                            <div style={{ marginBottom: '0.5rem' }}>
                              <strong>Gender:</strong> {protocolData.eligibility.gender}
                            </div>
                          )}
                          {protocolData.eligibility.key_inclusion && protocolData.eligibility.key_inclusion.length > 0 && (
                            <div style={{ marginBottom: '0.5rem' }}>
                              <strong>Key Inclusion:</strong>
                              <ul style={{ margin: '0.5rem 0 0 1.5rem' }}>
                                {protocolData.eligibility.key_inclusion.map((item, idx) => (
                                  <li key={idx}>{item}</li>
                                ))}
                              </ul>
                            </div>
                          )}
                        </div>
                      )}
                    </div>

                    <div className="button-group" style={{ marginTop: '2rem', display: 'flex', gap: '1rem', justifyContent: 'space-between' }}>
                      <button 
                        onClick={() => {
                          setEditingProtocol(false);
                          setProtocolData(null);
                        }}
                        style={{ background: '#f0f0f0', color: '#6b7280' }}
                      >
                        ← Upload Different File
                      </button>
                      <button 
                        onClick={handleSaveProtocolData}
                        className="primary"
                        disabled={!protocolData?.therapeutic_area}
                        title={!protocolData?.therapeutic_area ? 'Please select a therapeutic area to continue' : ''}
                      >
                        {protocolData?.therapeutic_area ? 'Continue to dataset configuration →' : 'Select Therapeutic Area to Continue'}
                      </button>
                    </div>
                  </>
                )}
              </div>
            )}

            {/* Step 1.25: Therapeutic Area Configuration — number of visits and days are configurable */}
            {currentStep === 1.25 && selectedMode === 'therapeutic_area' && selectedTherapeuticArea && (
              <div className="step-content">
                <h2 className="step-title">Step 1.25: Configure Study Parameters</h2>
                <p>Configure visit schedule and demographics for <strong>{selectedTherapeuticArea}</strong></p>

                <div className="config-section" style={{ marginTop: '2rem' }}>
                  <label>Number of Visits</label>
                  <input
                    type="number"
                    value={taConfig.num_visits === '' ? '' : taConfig.num_visits}
                    onChange={(e) => {
                      const raw = e.target.value;
                      if (raw === '') { setTaConfig({...taConfig, num_visits: ''}); return; }
                      const n = parseInt(raw, 10);
                      if (!Number.isNaN(n)) setTaConfig({...taConfig, num_visits: n});
                    }}
                    min="1"
                    max="50"
                    style={{ width: '100%', padding: '0.5rem', fontSize: '1rem' }}
                  />
                  <small style={{ color: '#6b7280', display: 'block', marginTop: '0.25rem' }}>
                    Total number of planned visits (including baseline)
                  </small>
                </div>

                <div className="config-section" style={{ marginTop: '1.5rem' }}>
                  <label>Days Between Visits</label>
                  <input
                    type="number"
                    value={taConfig.days_between_visits === '' ? '' : (taConfig.days_between_visits ?? 28)}
                    onChange={(e) => {
                      const raw = e.target.value;
                      if (raw === '') { setTaConfig({...taConfig, days_between_visits: ''}); return; }
                      const n = parseInt(raw, 10);
                      if (!Number.isNaN(n)) setTaConfig({...taConfig, days_between_visits: n});
                    }}
                    min="1"
                    max="365"
                    style={{ width: '100%', padding: '0.5rem', fontSize: '1rem' }}
                  />
                  <small style={{ color: '#6b7280', display: 'block', marginTop: '0.25rem' }}>
                    Average number of days between consecutive visits
                  </small>
                </div>

                <div className="config-section" style={{ marginTop: '1.5rem' }}>
                  <label>Male/Female Ratio</label>
                  <input
                    type="number"
                    value={taConfig.male_ratio === '' ? '' : (taConfig.male_ratio ?? 0.5)}
                    onChange={(e) => {
                      const raw = e.target.value;
                      if (raw === '') { setTaConfig({...taConfig, male_ratio: ''}); return; }
                      const val = parseFloat(raw);
                      if (!Number.isNaN(val) && val >= 0 && val <= 1) setTaConfig({...taConfig, male_ratio: val});
                    }}
                    min="0"
                    max="1"
                    step="0.1"
                    style={{ width: '100%', padding: '0.5rem', fontSize: '1rem' }}
                  />
                  <small style={{ color: '#6b7280', display: 'block', marginTop: '0.25rem' }}>
                    Ratio of male subjects (0.0 = all female, 1.0 = all male, 0.5 = 50/50)
                  </small>
                </div>

                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '1rem', marginTop: '1.5rem' }}>
                  <div className="config-section">
                    <label>Minimum Age</label>
                    <input
                      type="number"
                      value={taConfig.age_min === '' ? '' : taConfig.age_min}
                      onChange={(e) => {
                        const raw = e.target.value;
                        if (raw === '') { setTaConfig({...taConfig, age_min: ''}); return; }
                        const n = parseInt(raw, 10);
                        if (!Number.isNaN(n)) setTaConfig({...taConfig, age_min: n});
                      }}
                      min="0"
                      max="120"
                      style={{ width: '100%', padding: '0.5rem', fontSize: '1rem' }}
                    />
                  </div>
                  <div className="config-section">
                    <label>Maximum Age</label>
                    <input
                      type="number"
                      value={taConfig.age_max === '' ? '' : (taConfig.age_max ?? 75)}
                      onChange={(e) => {
                        const raw = e.target.value;
                        if (raw === '') { setTaConfig({...taConfig, age_max: ''}); return; }
                        const n = parseInt(raw, 10);
                        if (!Number.isNaN(n)) setTaConfig({...taConfig, age_max: n});
                      }}
                      min="0"
                      max="120"
                      style={{ width: '100%', padding: '0.5rem', fontSize: '1rem' }}
                    />
                  </div>
                </div>

                <div className="button-group" style={{ marginTop: '2rem', display: 'flex', gap: '1rem', justifyContent: 'space-between' }}>
                  <button 
                    onClick={() => setCurrentStep(1)} 
                    style={{ background: '#f0f0f0', color: '#6b7280' }}
                  >
                    ← Back to TA Selection
                  </button>
                  <button
                    onClick={async () => {
                      setLoadingDatasets(true);
                      try {
                        const data = await api.getDatasets(selectedTherapeuticArea);
                        if (data && (data.edc_datasets?.length > 0 || data.non_edc_datasets?.length > 0 || (data.non_edc_catalog && Object.keys(data.non_edc_catalog).length > 0))) {
                          setAvailableDatasets(data);
                          setSelectedEDCDatasets((data.edc_datasets || []).map(ds => ds.code));
                          setSelectedNonEDCDatasets([]);
                          setCurrentStep(1.5);
                        } else {
                          setAvailableDatasets(data || {});
                          setCurrentStep(1.5);
                        }
                      } catch (error) {
                        console.error('Error fetching datasets:', error);
                        alert('Error fetching datasets: ' + (error.message || 'Please check the backend is running and try again.'));
                      } finally {
                        setLoadingDatasets(false);
                      }
                    }}
                    style={{ background: '#3C2DDA', color: 'white' }}
                  >
                    Continue to Dataset Selection →
                  </button>
                </div>
              </div>
            )}

            {/* Step 1.5: Dataset Selection (Protocol and Therapeutic Area modes) */}
            {currentStep === 1.5 && (selectedMode === 'protocol' || selectedMode === 'therapeutic_area') && (
              <div className="step-content">
                <h2 className="step-title">Step 1.5: Select Datasets</h2>
                <p>Select EDC and non-EDC datasets to generate based on therapeutic area: <strong>{selectedMode === 'protocol' ? protocolData?.therapeutic_area : selectedTherapeuticArea}</strong></p>
                {selectedMode === 'protocol' && (protocolData?.protocol_datasets_display?.length > 0 || (protocolData?.dataset_to_catalog_mapping && Object.keys(protocolData.dataset_to_catalog_mapping).length > 0)) && (() => {
                  const displayList = protocolData?.protocol_datasets_display || [];
                  const mapping = protocolData?.dataset_to_catalog_mapping || {};
                  const SDTM_NAMES = { AE: 'Adverse Events', AG: 'Procedure Agents', CE: 'Clinical Events', CM: 'Concomitant/Prior Medications', CO: 'Comments', CP: 'Cell Phenotype Findings', CV: 'Cardiovascular System Findings', DA: 'Drug Accountability', DD: 'Death Details', DM: 'Demographics', DS: 'Disposition', DV: 'Protocol Deviations', EC: 'Exposure as Collected', EG: 'ECG', EX: 'Exposure', FA: 'Findings About', GF: 'Genomics Findings', HO: 'Healthcare Encounters', IE: 'Inclusion/Exclusion Criteria', LB: 'Laboratory Test Results', MB: 'Microbiology Specimen', MH: 'Medical History', MI: 'Microscopic Findings', MK: 'Musculoskeletal System Findings', ML: 'Meal Data', MS: 'Microbiology Susceptibility', NV: 'Nervous System Findings', OE: 'Ophthalmic Examinations', PC: 'Pharmacokinetics Concentrations', PE: 'Physical Examination', PR: 'Procedures', RE: 'Respiratory System Findings', RP: 'Reproductive System Findings', RS: 'Disease Response', SA: 'Clinical and Adverse Events', SC: 'Subject Characteristics', SR: 'Skin Response', SU: 'Substance Use', TR: 'Tumor Results', TU: 'Tumor Identification', UR: 'Urinary System Findings', VS: 'Vital Signs' };
                  const mappedOnly = displayList.length > 0
                    ? displayList.filter(row => row.sdtm_code)
                    : Object.entries(mapping).filter(([, code]) => code).map(([name, code]) => ({ protocol_name: name, sdtm_code: code, sdtm_full_name: SDTM_NAMES[code] || code }));
                  if (mappedOnly.length === 0) return null;
                  return (
                  <div style={{ marginBottom: '1.5rem', padding: '1rem', background: '#e8f4f8', border: '1px solid #0ea5e9', borderRadius: '8px' }}>
                    <strong style={{ color: '#0369a1' }}>From protocol (CDASH mapped)</strong>
                    <p style={{ fontSize: '0.9rem', color: '#0369a1', margin: '0.5rem 0 0.75rem 0' }}>
                      Only protocol datasets that have a CDASH mapping. These are pre-selected for generation. (Full list is shown after parsing.)
                    </p>
                    <div style={{ overflowX: 'auto', maxHeight: '320px', overflowY: 'auto' }}>
                      <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: '0.9rem' }}>
                        <thead>
                          <tr style={{ borderBottom: '1px solid #0ea5e9', background: 'rgba(14,165,233,0.1)' }}>
                            <th style={{ padding: '0.4rem 0.6rem', textAlign: 'left' }}>Protocol dataset</th>
                            <th style={{ padding: '0.4rem 0.6rem', textAlign: 'left' }}>CDASH code</th>
                            <th style={{ padding: '0.4rem 0.6rem', textAlign: 'left' }}>CDASH description</th>
                          </tr>
                        </thead>
                        <tbody>
                          {mappedOnly.map((row, i) => {
                              const origName = row.protocol_name || '';
                              const displayName = (protocolDatasetNameEdits[origName] !== undefined && protocolDatasetNameEdits[origName] !== '') ? protocolDatasetNameEdits[origName] : origName;
                              return (
                            <tr key={i} style={{ borderBottom: '1px solid #e0f2fe' }}>
                              <td style={{ padding: '0.4rem 0.6rem' }}>{displayName}</td>
                              <td style={{ padding: '0.4rem 0.6rem', fontWeight: 600 }}>{row.sdtm_code || '—'}</td>
                              <td style={{ padding: '0.4rem 0.6rem', color: '#475569' }}>{row.sdtm_full_name || (row.sdtm_code ? SDTM_NAMES[row.sdtm_code] : '') || '—'}</td>
                            </tr>
                          );
                          })}
                        </tbody>
                      </table>
                    </div>
                  </div>
                  );
                })()}
                {loadingDatasets ? (
                  <div style={{ textAlign: 'center', padding: '3rem' }}>
                    <p>Loading available datasets...</p>
                  </div>
                ) : availableDatasets && (availableDatasets.edc_datasets || availableDatasets.non_edc_datasets) ? (
                  <>
                    {/* Suggested (catalog, not in protocol) - only when protocol mode with mapping */}
                    {selectedMode === 'protocol' && protocolData?.dataset_to_catalog_mapping && Object.keys(protocolData.dataset_to_catalog_mapping).length > 0 && (() => {
                      const mappedCodes = new Set(Object.values(protocolData.dataset_to_catalog_mapping).filter(Boolean));
                      const suggestedEdc = (availableDatasets.edc_datasets || []).filter(d => !mappedCodes.has(d.code));
                      const suggestedNonEdc = (availableDatasets.non_edc_datasets || []).filter(d => !mappedCodes.has(d.code));
                      if (suggestedEdc.length === 0 && suggestedNonEdc.length === 0) return null;
                      return (
                        <div style={{ marginTop: '1.5rem', marginBottom: '1rem', padding: '1rem', background: '#f0fdf4', border: '1px solid #86efac', borderRadius: '8px' }}>
                          <h3 className="section-title" style={{ marginBottom: '0.5rem', fontSize: '1rem', color: '#166534' }}>
                            Suggested (catalog, not in protocol)
                          </h3>
                          <p style={{ fontSize: '0.9rem', color: '#15803d', marginBottom: '0.75rem' }}>
                            Add any dataset below that is in the catalog for this therapeutic area but was not mapped from the protocol.
                          </p>
                          <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.5rem' }}>
                            {suggestedEdc.concat(suggestedNonEdc).map(dataset => {
                              const isSelected = selectedEDCDatasets.includes(dataset.code) || selectedNonEDCDatasets.includes(dataset.code);
                              return (
                                <span
                                  key={dataset.code}
                                  onClick={() => {
                                    if ((availableDatasets.edc_datasets || []).some(d => d.code === dataset.code)) {
                                      setSelectedEDCDatasets(prev => isSelected ? prev.filter(c => c !== dataset.code) : [...prev, dataset.code]);
                                    } else {
                                      setSelectedNonEDCDatasets(prev => isSelected ? prev.filter(c => c !== dataset.code) : [...prev, dataset.code]);
                                      const sourceKey = Object.entries(availableDatasets.non_edc_catalog || {}).find(([, info]) => (info?.datasets || []).includes(dataset.code))?.[0];
                                      if (sourceKey && !selectedNonEDCSources.includes(sourceKey)) setSelectedNonEDCSources(prev => [...prev, sourceKey]);
                                    }
                                  }}
                                  style={{
                                    padding: '0.35rem 0.75rem',
                                    borderRadius: '6px',
                                    fontSize: '0.85rem',
                                    background: isSelected ? '#166534' : 'white',
                                    color: isSelected ? 'white' : '#166534',
                                    border: `1px solid ${isSelected ? '#166534' : '#86efac'}`,
                                    cursor: 'pointer',
                                    fontWeight: isSelected ? 600 : 500
                                  }}
                                >
                                  {dataset.code} – {dataset.description || dataset.code}
                                </span>
                              );
                            })}
                          </div>
                        </div>
                      );
                    })()}
                    {/* EDC Datasets */}
                    {availableDatasets.edc_datasets && availableDatasets.edc_datasets.length > 0 && (
                    <div style={{ marginTop: '2rem' }}>
                      <h3 className="section-title" style={{ marginBottom: '1rem', paddingBottom: '0.5rem' }}>
                        EDC Datasets (Electronic Data Capture) - {availableDatasets.edc_datasets.length} available
                      </h3>
                      <div style={{ display: 'flex', gap: '0.5rem', marginBottom: '1rem', flexWrap: 'wrap' }}>
                        <button
                          type="button"
                          onClick={() => setSelectedEDCDatasets((availableDatasets.edc_datasets || []).map(d => d.code))}
                          style={{ padding: '0.4rem 0.75rem', fontSize: '0.9rem', border: '1px solid #3C2DDA', borderRadius: '6px', background: '#f0f4ff', color: '#3C2DDA', cursor: 'pointer' }}
                        >
                          Select All EDC
                        </button>
                        <button
                          type="button"
                          onClick={() => setSelectedEDCDatasets([])}
                          style={{ padding: '0.4rem 0.75rem', fontSize: '0.9rem', border: '1px solid #6b7280', borderRadius: '6px', background: '#f9fafb', color: '#6b7280', cursor: 'pointer' }}
                        >
                          Deselect All EDC
                        </button>
                      </div>
                      <div style={{ 
                        display: 'grid', 
                        gridTemplateColumns: 'repeat(auto-fill, minmax(250px, 1fr))', 
                        gap: '1rem' 
                      }}>
                        {availableDatasets.edc_datasets.map(dataset => (
                          <div
                            key={dataset.code}
                            onClick={() => {
                              if (selectedEDCDatasets.includes(dataset.code)) {
                                setSelectedEDCDatasets(selectedEDCDatasets.filter(c => c !== dataset.code));
                              } else {
                                setSelectedEDCDatasets([...selectedEDCDatasets, dataset.code]);
                              }
                            }}
                            style={{
                              border: `2px solid ${selectedEDCDatasets.includes(dataset.code) ? '#3C2DDA' : '#e0e0e0'}`,
                              borderRadius: '8px',
                              padding: '1rem',
                              cursor: 'pointer',
                              background: selectedEDCDatasets.includes(dataset.code) ? '#f0f4ff' : 'white',
                              transition: 'all 0.2s ease'
                            }}
                          >
                            <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem', marginBottom: '0.5rem' }}>
                              <input
                                type="checkbox"
                                checked={selectedEDCDatasets.includes(dataset.code)}
                                onChange={() => {}}
                                style={{ width: '20px', height: '20px', cursor: 'pointer' }}
                              />
                              <strong style={{ fontSize: '1.1rem' }}>{dataset.code}</strong>
                            </div>
                            <p style={{ 
                              margin: 0, 
                              fontSize: '0.85rem', 
                              color: '#6b7280',
                              marginLeft: '2rem'
                            }}>
                              {dataset.description}
                            </p>
                          </div>
                        ))}
                      </div>
                    </div>
                    )}

                    {/* Non-EDC Sources and Datasets */}
                    {availableDatasets && availableDatasets.non_edc_catalog && Object.keys(availableDatasets.non_edc_catalog).length > 0 && (
                    <div style={{ marginTop: '3rem' }}>
                      <h3 className="section-title" style={{ marginBottom: '1rem', paddingBottom: '0.5rem' }}>
                        Non-EDC Sources & Datasets (Supporting Data)
                      </h3>
                      <p style={{ fontSize: '0.9rem', color: '#6b7280', marginBottom: '0.5rem' }}>
                        Select non-EDC data sources. Each source provides specific datasets that will be generated.
                      </p>
                      <div style={{ display: 'flex', gap: '0.5rem', marginBottom: '1rem', flexWrap: 'wrap' }}>
                        <button
                          type="button"
                          onClick={() => {
                            const allSources = Object.keys(availableDatasets.non_edc_catalog || {});
                            const allNonEdcDatasets = (allSources || []).reduce((acc, key) => {
                              const info = availableDatasets.non_edc_catalog[key];
                              const list = (info && info.datasets) ? info.datasets : [];
                              const codes = list.map(d => (typeof d === 'object' && d && d.code != null) ? d.code : d);
                              return acc.concat(codes);
                            }, []);
                            setSelectedNonEDCSources(allSources);
                            setSelectedNonEDCDatasets([...new Set([...(selectedNonEDCDatasets || []), ...allNonEdcDatasets])]);
                          }}
                          style={{ padding: '0.4rem 0.75rem', fontSize: '0.9rem', border: '1px solid #040D43', borderRadius: '6px', background: '#f5f0ff', color: '#040D43', cursor: 'pointer' }}
                        >
                          Select All Non-EDC
                        </button>
                        <button
                          type="button"
                          onClick={() => {
                            setSelectedNonEDCSources([]);
                            setSelectedNonEDCDatasets([]);
                          }}
                          style={{ padding: '0.4rem 0.75rem', fontSize: '0.9rem', border: '1px solid #6b7280', borderRadius: '6px', background: '#f9fafb', color: '#6b7280', cursor: 'pointer' }}
                        >
                          Deselect All Non-EDC
                        </button>
                      </div>
                      <div style={{ 
                        display: 'grid', 
                        gridTemplateColumns: 'repeat(auto-fill, minmax(300px, 1fr))', 
                        gap: '1rem' 
                      }}>
                        {Object.entries(availableDatasets.non_edc_catalog || {}).map(([sourceKey, sourceInfo]) => {
                          if (!sourceInfo || !sourceKey) return null; // Skip if sourceInfo or sourceKey is undefined
                          const sourceLabel = (sourceInfo && sourceInfo.label) ? sourceInfo.label : sourceKey;
                          const sourceDatasets = (sourceInfo && Array.isArray(sourceInfo.datasets)) ? sourceInfo.datasets : [];
                          const isSourceSelected = selectedNonEDCSources && selectedNonEDCSources.includes(sourceKey);

                          return (
                            <div
                              key={sourceKey}
                              style={{
                                border: `2px solid ${isSourceSelected ? '#040D43' : '#e5e7eb'}`,
                                borderRadius: '8px',
                                padding: '1rem',
                                cursor: 'pointer',
                                background: isSourceSelected ? '#f5f0ff' : 'white',
                                transition: 'all 0.2s ease'
                              }}
                            >
                              <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem', marginBottom: '0.75rem' }}>
                                <input
                                  type="checkbox"
                                  checked={isSourceSelected}
                                  onChange={() => {
                                    if (isSourceSelected) {
                                      // Deselect source and its datasets
                                      setSelectedNonEDCSources(selectedNonEDCSources.filter(s => s !== sourceKey));
                                      setSelectedNonEDCDatasets(selectedNonEDCDatasets.filter(ds => !sourceDatasets.includes(ds)));
                                    } else {
                                      // Select source and all its datasets
                                      setSelectedNonEDCSources([...selectedNonEDCSources, sourceKey]);
                                      const newDatasets = [...new Set([...selectedNonEDCDatasets, ...sourceDatasets])];
                                      setSelectedNonEDCDatasets(newDatasets);
                                    }
                                  }}
                                  style={{ width: '20px', height: '20px', cursor: 'pointer' }}
                                />
                                <strong style={{ fontSize: '1.1rem', color: '#040D43' }}>{sourceLabel}</strong>
                              </div>
                              
                              {sourceDatasets.length > 0 ? (
                                <div style={{ marginLeft: '2rem', marginTop: '0.5rem' }}>
                                  <p style={{ fontSize: '0.85rem', color: '#6b7280', marginBottom: '0.5rem', fontWeight: '500' }}>
                                    Provides datasets:
                                  </p>
                                  <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.5rem' }}>
                                    {sourceDatasets.map(datasetCode => {
                                      if (!datasetCode) return null; // Skip if datasetCode is undefined
                                      const dataset = (availableDatasets.non_edc_datasets || []).find(d => d && d.code === datasetCode);
                                      const isDatasetSelected = selectedNonEDCDatasets.includes(datasetCode);
                                      return (
                                        <span
                                          key={datasetCode}
                                          onClick={(e) => {
                                            e.stopPropagation();
                                            if (isDatasetSelected) {
                                              setSelectedNonEDCDatasets(selectedNonEDCDatasets.filter(ds => ds !== datasetCode));
                                              // If all datasets deselected, deselect source
                                              const remainingDatasets = selectedNonEDCDatasets.filter(ds => ds !== datasetCode);
                                              if (sourceDatasets.every(ds => !remainingDatasets.includes(ds))) {
                                                setSelectedNonEDCSources(selectedNonEDCSources.filter(s => s !== sourceKey));
                                              }
                                            } else {
                                              setSelectedNonEDCDatasets([...selectedNonEDCDatasets, datasetCode]);
                                              // If dataset selected, ensure source is selected
                                              if (!isSourceSelected) {
                                                setSelectedNonEDCSources([...selectedNonEDCSources, sourceKey]);
                                              }
                                            }
                                          }}
                                          style={{
                                            padding: '0.25rem 0.75rem',
                                            borderRadius: '4px',
                                            fontSize: '0.85rem',
                                            background: isDatasetSelected ? '#040D43' : '#f0f0f0',
                                            color: isDatasetSelected ? 'white' : '#666',
                                            cursor: 'pointer',
                                            border: `1px solid ${isDatasetSelected ? '#040D43' : '#ddd'}`,
                                            fontWeight: isDatasetSelected ? '500' : 'normal'
                                          }}
                                        >
                                          {datasetCode}
                                          {dataset && ` - ${dataset.description}`}
                                        </span>
                                      );
                                    })}
                                  </div>
                                </div>
                              ) : (
                                <p style={{ fontSize: '0.85rem', color: '#999', marginLeft: '2rem', fontStyle: 'italic' }}>
                                  No datasets available yet
                                </p>
                              )}
                            </div>
                          );
                        })}
                      </div>
                    </div>
                    )}

                    {/* Summary */}
                    <div style={{ 
                      marginTop: '2rem', 
                      padding: '1rem', 
                      background: '#f0f4ff', 
                      borderRadius: '8px',
                      border: '1px solid #3C2DDA'
                    }}>
                      <strong>Selected Datasets:</strong>
                      <div style={{ marginTop: '0.5rem' }}>
                        <span style={{ color: '#3C2DDA' }}>
                          EDC: {selectedEDCDatasets.length} dataset{selectedEDCDatasets.length !== 1 ? 's' : ''}
                        </span>
                        {selectedEDCDatasets.length > 0 && (
                          <span style={{ marginLeft: '1rem', fontSize: '0.9rem' }}>
                            ({selectedEDCDatasets.join(', ')})
                          </span>
                        )}
                      </div>
                      <div style={{ marginTop: '0.5rem' }}>
                        <span style={{ color: '#040D43' }}>
                          Non-EDC: {selectedNonEDCSources.length} source{selectedNonEDCSources.length !== 1 ? 's' : ''}, {selectedNonEDCDatasets.length} dataset{selectedNonEDCDatasets.length !== 1 ? 's' : ''}
                        </span>
                        {selectedNonEDCSources.length > 0 && (
                          <span style={{ marginLeft: '1rem', fontSize: '0.9rem' }}>
                            Sources: {selectedNonEDCSources.map(key => availableDatasets?.non_edc_catalog?.[key]?.label || key).join(', ')}
                          </span>
                        )}
                        {selectedNonEDCDatasets.length > 0 && (
                          <span style={{ marginLeft: '1rem', fontSize: '0.9rem' }}>
                            Datasets: ({selectedNonEDCDatasets.join(', ')})
                          </span>
                        )}
                      </div>
                      <div style={{ marginTop: '0.5rem', fontWeight: 'bold' }}>
                        Total: {selectedEDCDatasets.length + selectedNonEDCDatasets.length} dataset{selectedEDCDatasets.length + selectedNonEDCDatasets.length !== 1 ? 's' : ''}
                      </div>
                    </div>

                    <div className="button-group" style={{ marginTop: '2rem', display: 'flex', gap: '1rem', justifyContent: 'space-between' }}>
                      <button 
                        onClick={() => {
                          if (selectedMode === 'protocol') {
                            setCurrentStep(1);
                            setEditingProtocol(true);
                          } else {
                            setCurrentStep(1);
                          }
                        }}
                        style={{ background: '#f0f0f0', color: '#6b7280' }}
                      >
                        {selectedMode === 'protocol' ? '← Back to Protocol Review' : '← Back to Therapeutic Area Selection'}
                      </button>
                      <button 
                        onClick={() => {
                          // Store selected datasets and proceed
                          // Initialize generation config with protocol data if available
                          if (selectedMode === 'protocol' && protocolData?.sample_size_from_protocol) {
                            setGenerationConfig(prev => ({
                              ...prev,
                              num_subjects: protocolData.sample_size_from_protocol,
                              domain_knobs: prev.domain_knobs || {}
                            }));
                          }
                          setCurrentStep(2);
                        }}
                        className="primary"
                        disabled={selectedEDCDatasets.length === 0 && selectedNonEDCDatasets.length === 0}
                      >
                        Continue to Configuration →
                      </button>
                    </div>
                  </>
                ) : (
                  <div style={{ textAlign: 'center', padding: '3rem' }}>
                    <p style={{ color: '#d32f2f', marginBottom: '1rem' }}>
                      {availableDatasets ? 
                        'No datasets available for this therapeutic area. Please check the backend configuration.' :
                        'Failed to load datasets. Please check your connection and try again.'}
                    </p>
                    {availableDatasets && (
                      <div style={{ textAlign: 'left', background: '#fff3cd', padding: '1rem', borderRadius: '4px', marginBottom: '1rem' }}>
                        <p><strong>Debug Info:</strong></p>
                        <p>EDC datasets: {availableDatasets.edc_datasets?.length || 0}</p>
                        <p>Non-EDC datasets: {availableDatasets.non_edc_datasets?.length || 0}</p>
                        <pre style={{ fontSize: '0.85rem', overflow: 'auto' }}>
                          {JSON.stringify(availableDatasets, null, 2)}
                        </pre>
                      </div>
                    )}
                    <div style={{ display: 'flex', gap: '1rem', justifyContent: 'center', flexWrap: 'wrap', marginTop: '1rem' }}>
                      {selectedMode === 'therapeutic_area' && (
                        <button 
                          onClick={() => setCurrentStep(1.25)}
                          style={{ background: '#f0f0f0', color: '#6b7280' }}
                        >
                          ← Back to Configure and Retry
                        </button>
                      )}
                      <button 
                        onClick={() => setCurrentStep(2)}
                        className="primary"
                      >
                        Continue to Configuration
                      </button>
                    </div>
                  </div>
                )}
              </div>
            )}

            {/* Step 1: Upload - Other modes */}
            {currentStep === 1 && selectedMode !== 'protocol' && (
              <div className="step-content">
                {selectedMode === 'als' && (
                  <>
                    <h2>Step 1: Upload ALS Template</h2>
                    <p>Upload your ALS (Architect loader spreadsheet) template Excel file to generate realistic clinical trial data</p>
                    <div className="upload-area" style={{ marginTop: '2rem' }}>
                      <input
                        type="file"
                        id="als-template-upload"
                        accept=".xlsx,.xls"
                        onChange={handleALSTemplateUpload}
                        disabled={uploading}
                      />
                      <label htmlFor="als-template-upload" className="upload-button">
                        {uploading ? 'Uploading...' : 'Choose ALS Template File'}
                      </label>
                      <p className="upload-hint">
                        Upload an Excel file (.xlsx or .xls) containing your Architect loader spreadsheet template structure
                      </p>
                    </div>
                    <div className="button-group" style={{ marginTop: '2rem', display: 'flex', gap: '1rem', justifyContent: 'flex-end' }}>
                      <button onClick={handleBackToSelection} style={{ background: '#f0f0f0', color: '#6b7280' }}>
                        ↶ Back to Selection
                      </button>
                    </div>
                  </>
                )}


                {selectedMode === 'therapeutic_area' && (
                  <>
                    <h2 className="step-title">Step 1: Select Therapeutic Area</h2>
                    <p>Choose a therapeutic area to generate data for</p>
                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', gap: '1rem', marginTop: '2rem' }}>
                  {['Oncology', 'Cardiology', 'Neurology', 'Immunology', 'Endocrinology', 'Other'].map(area => (
                    <button
                      key={area}
                      onClick={() => {
                        setSelectedTherapeuticArea(area);
                        // Navigate to configuration step first (use 1.25 as decimal for step numbering)
                        setCurrentStep(1.25);
                      }}
                      style={{
                        padding: '1.5rem',
                        border: '2px solid #3C2DDA',
                        borderRadius: '8px',
                        background: 'white',
                        cursor: 'pointer',
                        fontSize: '1rem',
                        fontWeight: '500'
                      }}
                    >
                      {area}
                    </button>
                  ))}
                </div>
                <div className="button-group" style={{ marginTop: '2rem', display: 'flex', gap: '1rem', justifyContent: 'flex-end' }}>
                  <button onClick={handleBackToSelection} style={{ background: '#f0f0f0', color: '#6b7280' }}>
                    ↶ Back to Selection
                  </button>
                    </div>
                  </>
                )}


                {selectedMode === 'sample_data' && (
                  <>
                    <h2>Step 1: Upload Sample Datasets</h2>
                    <p>Upload your template files (CSV, Excel, Parquet, JSON, Text, or ZIP)</p>
                    <div className="upload-area">
                      <input
                        type="file"
                        id="file-upload"
                        multiple
                        accept=".csv,.xlsx,.xls,.parquet,.json,.txt,.tsv,.zip"
                        onChange={handleFileUpload}
                        disabled={uploading}
                      />
                      <label htmlFor="file-upload" className="upload-button">
                        {uploading ? 'Uploading...' : 'Choose Files'}
                      </label>
                      <p className="upload-hint">
                        Supports: CSV, Excel (.xlsx, .xls), Parquet, JSON, Text (.txt, .tsv), or ZIP archive
                      </p>
                    </div>
                    <div className="button-group" style={{ marginTop: '2rem', display: 'flex', gap: '1rem', justifyContent: 'flex-end' }}>
                      <button onClick={handleBackToSelection} style={{ background: '#f0f0f0', color: '#6b7280' }}>
                        ↶ Back to Selection
                      </button>
                    </div>
                  </>
                )}
              </div>
            )}

            {/* Step 1.5: ALS Template Review (separate from Step 1) */}
            {currentStep === 1.5 && selectedMode === 'als' && alsStructure && (
              <div className="step-content">
                <h2 className="step-title">Step 1.5: Review ALS Template Structure</h2>
                <p>Template parsed successfully! Review the structure and configure generation parameters.</p>
                
                <div style={{ 
                  background: '#f0f4ff', 
                  padding: '1.5rem', 
                  borderRadius: '8px', 
                  marginTop: '2rem',
                  border: '2px solid #3C2DDA'
                }}>
                  <h3 className="section-title" style={{ marginTop: 0 }}>Template Structure</h3>
                  <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: '1rem', marginTop: '1rem', maxWidth: '400px' }}>
                    <div>
                      <strong>Datasets:</strong> {alsDictionary?.totals?.datasetCount ?? alsStructure.num_forms ?? 0}
                    </div>
                    <div>
                      <strong>Fields:</strong> {alsStructure.num_fields ?? 0}
                    </div>
                    <div>
                      <strong>Visits:</strong> {alsStructure.num_visits ?? 0}
                    </div>
                  </div>
                </div>

                {/* Dataset Preview Panel */}
                <div style={{ 
                  marginTop: '2rem',
                  border: '1px solid #ddd',
                  borderRadius: '8px',
                  overflow: 'hidden',
                  backgroundColor: 'white'
                }}>
                  <h3 className="section-title" style={{ margin: 0, padding: '1rem', fontSize: '1.1rem', fontWeight: 'bold' }}>
                    Dataset & Field Preview
                  </h3>
                  
                  {alsDictionary && alsDictionary.datasets && alsDictionary.datasets.length > 0 ? (
                    <div style={{ 
                      display: 'grid', 
                      gridTemplateColumns: '350px 1fr', 
                      gap: 0,
                      minHeight: '500px',
                      maxHeight: '700px'
                    }}>
                      {/* Left Panel: Dataset/Domain List */}
                      <div style={{ 
                        borderRight: '1px solid #ddd',
                        overflowY: 'auto',
                        background: '#fafafa'
                      }}>
                        <div style={{ padding: '0.75rem', background: '#f0f0f0', borderBottom: '1px solid #ddd' }}>
                          <strong style={{ fontSize: '0.95rem' }}>Dataset / Domain ({alsDictionary.totals.datasetCount})</strong>
                        </div>
                        <table style={{ width: '100%', borderCollapse: 'collapse' }}>
                          <thead>
                            <tr style={{ background: '#f5f5f5', borderBottom: '2px solid #ddd' }}>
                              <th style={{ padding: '0.75rem', textAlign: 'left', fontSize: '0.9rem', fontWeight: 'bold' }}>Dataset</th>
                              <th style={{ padding: '0.75rem', textAlign: 'center', fontSize: '0.9rem', fontWeight: 'bold' }}>Fields</th>
                            </tr>
                          </thead>
                          <tbody>
                            {alsDictionary.datasets.map((dataset) => (
                              <tr
                                key={dataset.id}
                                onClick={() => {
                                  setSelectedDataset(dataset.id);
                                  setFieldSearchTerm('');
                                  setShowAllFields(false);
                                }}
                                style={{
                                  cursor: 'pointer',
                                  background: selectedDataset === dataset.id ? '#e3f2fd' : 'white',
                                  borderBottom: '1px solid #eee',
                                  transition: 'background 0.2s'
                                }}
                                onMouseEnter={(e) => {
                                  if (selectedDataset !== dataset.id) {
                                    e.currentTarget.style.background = '#f5f5f5';
                                  }
                                }}
                                onMouseLeave={(e) => {
                                  if (selectedDataset !== dataset.id) {
                                    e.currentTarget.style.background = 'white';
                                  }
                                }}
                              >
                                <td style={{ padding: '0.75rem', fontWeight: selectedDataset === dataset.id ? 'bold' : 'normal', fontSize: '0.9rem' }}>
                                  {dataset.name}
                                </td>
                                <td style={{ padding: '0.75rem', textAlign: 'center', fontSize: '0.9rem' }}>
                                  {dataset.fieldCount}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                      
                      {/* Right Panel: Fields in Selected Dataset */}
                      <div style={{ 
                        display: 'flex',
                        flexDirection: 'column',
                        overflow: 'hidden',
                        background: 'white'
                      }}>
                        {selectedDataset ? (() => {
                          const dataset = alsDictionary.datasets.find(d => d.id === selectedDataset);
                          if (!dataset) return <div style={{ padding: '2rem', textAlign: 'center', color: '#6b7280' }}>Dataset not found</div>;
                          
                          // Filter fields by search term
                          const filteredFields = dataset.fields.filter(field => {
                            if (!fieldSearchTerm) return true;
                            const searchLower = fieldSearchTerm.toLowerCase();
                            return (field.name && field.name.toLowerCase().includes(searchLower)) ||
                                   (field.label && field.label.toLowerCase().includes(searchLower));
                          });
                          
                          // Limit display to 50 unless showAllFields is true
                          const displayFields = showAllFields ? filteredFields : filteredFields.slice(0, 50);
                          const hasMore = filteredFields.length > 50 && !showAllFields;
                          
                          return (
                            <>
                              <div style={{ 
                                padding: '1rem', 
                                background: '#f0f0f0', 
                                borderBottom: '2px solid #3C2DDA',
                                display: 'flex', 
                                gap: '0.5rem', 
                                alignItems: 'center',
                                flexWrap: 'wrap'
                              }}>
                                <div style={{ flex: '0 0 auto', display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                                  <strong style={{ fontSize: '1rem', color: '#333' }}>Dataset:</strong>
                                  <span style={{ 
                                    fontSize: '1rem', 
                                    fontWeight: 'bold', 
                                    color: '#3C2DDA',
                                    padding: '0.25rem 0.75rem',
                                    background: 'white',
                                    borderRadius: '4px',
                                    border: '1px solid #3C2DDA'
                                  }}>
                                    {dataset.name}
                                  </span>
                                  <span style={{ fontSize: '0.9rem', color: '#6b7280', marginLeft: '0.5rem' }}>
                                    ({dataset.fieldCount} fields)
                                  </span>
                                </div>
                                <input
                                  type="text"
                                  placeholder="Search by variable name or label..."
                                  value={fieldSearchTerm}
                                  onChange={(e) => setFieldSearchTerm(e.target.value)}
                                  style={{
                                    flex: '1',
                                    minWidth: '200px',
                                    padding: '0.5rem',
                                    border: '1px solid #ddd',
                                    borderRadius: '4px',
                                    fontSize: '0.9rem'
                                  }}
                                />
                                {hasMore && (
                                  <button
                                    onClick={() => setShowAllFields(true)}
                                    style={{
                                      padding: '0.5rem 1rem',
                                      background: '#3C2DDA',
                                      color: 'white',
                                      border: 'none',
                                      borderRadius: '4px',
                                      cursor: 'pointer',
                                      fontSize: '0.85rem',
                                      fontWeight: 'bold'
                                    }}
                                  >
                                    Show All ({filteredFields.length})
                                  </button>
                                )}
                                {showAllFields && filteredFields.length > 50 && (
                                  <button
                                    onClick={() => setShowAllFields(false)}
                                    style={{
                                      padding: '0.5rem 1rem',
                                      background: '#999',
                                      color: 'white',
                                      border: 'none',
                                      borderRadius: '4px',
                                      cursor: 'pointer',
                                      fontSize: '0.85rem'
                                    }}
                                  >
                                    Show Less
                                  </button>
                                )}
                              </div>
                              
                              <div style={{ flex: '1', overflowY: 'auto', padding: '0.5rem' }}>
                                {displayFields.length === 0 ? (
                                  <div style={{ padding: '2rem', textAlign: 'center', color: '#6b7280' }}>
                                    No fields match "{fieldSearchTerm}"
                                  </div>
                                ) : (
                                  <table style={{ width: '100%', borderCollapse: 'collapse' }}>
                                    <thead style={{ position: 'sticky', top: 0, background: 'white', zIndex: 10 }}>
                                      <tr style={{ borderBottom: '2px solid #ddd', background: '#f9f9f9' }}>
                                        <th style={{ padding: '0.75rem', textAlign: 'left', fontSize: '0.9rem', fontWeight: 'bold' }}>Variable</th>
                                        <th style={{ padding: '0.75rem', textAlign: 'left', fontSize: '0.9rem', fontWeight: 'bold' }}>Field Label</th>
                                        <th style={{ padding: '0.75rem', textAlign: 'left', fontSize: '0.9rem', fontWeight: 'bold' }}>Type</th>
                                        <th style={{ padding: '0.75rem', textAlign: 'center', fontSize: '0.9rem', fontWeight: 'bold' }}>Required</th>
                                        <th style={{ padding: '0.75rem', textAlign: 'left', fontSize: '0.9rem', fontWeight: 'bold' }}>Codelist</th>
                                      </tr>
                                    </thead>
                                    <tbody>
                                      {displayFields.map((field, idx) => (
                                        <tr key={idx} style={{ borderBottom: '1px solid #eee' }}>
                                          <td style={{ padding: '0.75rem', fontFamily: 'monospace', fontSize: '0.9rem', fontWeight: '500' }}>
                                            {field.name || '—'}
                                          </td>
                                          <td style={{ padding: '0.75rem', fontSize: '0.9rem' }}>
                                            {field.label || '—'}
                                          </td>
                                          <td style={{ padding: '0.75rem', fontSize: '0.9rem', color: '#6b7280' }}>
                                            {field.type || '—'}
                                            {field.length && ` (${field.length})`}
                                            {field.format && ` [${field.format}]`}
                                          </td>
                                          <td style={{ padding: '0.75rem', textAlign: 'center' }}>
                                            {field.required ? (
                                              <span style={{ color: '#d32f2f', fontWeight: 'bold' }}>Yes</span>
                                            ) : (
                                              <span style={{ color: '#999' }}>No</span>
                                            )}
                                          </td>
                                          <td style={{ padding: '0.75rem', fontSize: '0.85rem', maxWidth: '300px', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                                            {field.codelist ? (
                                              Array.isArray(field.codelist) ? (
                                                <span title={field.codelist.join(', ')}>
                                                  {field.codelist.length} values
                                                </span>
                                              ) : (
                                                <span>{field.codelist}</span>
                                              )
                                            ) : (
                                              <span style={{ color: '#999' }}>—</span>
                                            )}
                                          </td>
                                        </tr>
                                      ))}
                                    </tbody>
                                  </table>
                                )}
                                {hasMore && (
                                  <div style={{ padding: '1rem', textAlign: 'center', color: '#6b7280', fontSize: '0.85rem', borderTop: '1px solid #eee', background: '#f9f9f9' }}>
                                    Showing 50 of {filteredFields.length} fields. Use search to filter or click "Show All" to see all fields.
                                  </div>
                                )}
                              </div>
                            </>
                          );
                        })() : (
                          <div style={{ padding: '3rem', textAlign: 'center', color: '#6b7280', background: '#fafafa' }}>
                            <div style={{ fontSize: '1.1rem', marginBottom: '0.5rem', fontWeight: '500' }}>Select a Dataset</div>
                            <div style={{ fontSize: '0.9rem' }}>Click on a dataset from the list to preview its fields</div>
                          </div>
                        )}
                      </div>
                    </div>
                  ) : (
                    <div style={{ padding: '3rem', textAlign: 'center', color: '#6b7280', background: '#fafafa' }}>
                      <div style={{ fontSize: '1.1rem', marginBottom: '0.5rem', fontWeight: '500' }}>No Dataset Preview Available</div>
                      <div style={{ fontSize: '0.9rem' }}>Upload an ALS template to see dataset and field preview</div>
                    </div>
                  )}
                </div>

                <div className="config-section" style={{ marginTop: '2rem' }}>
                  <label>Number of Subjects</label>
                  <input
                    type="number"
                    value={alsNumSubjects === '' ? '' : alsNumSubjects}
                    onChange={(e) => {
                      const raw = e.target.value;
                      if (raw === '') { setAlsNumSubjects(''); return; }
                      const n = parseInt(raw, 10);
                      if (!Number.isNaN(n)) setAlsNumSubjects(n);
                    }}
                    min="1"
                    max="10000"
                    style={{ width: '100%', padding: '0.75rem', fontSize: '1rem', border: '1px solid #ddd', borderRadius: '6px' }}
                  />
                  <p style={{ fontSize: '0.85rem', color: '#6b7280', marginTop: '0.25rem' }}>
                    Generate data for {alsNumSubjects === '' ? '100' : alsNumSubjects} subjects
                  </p>
                </div>

                <div className="config-section" style={{ marginTop: '1rem' }}>
                  <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                    <input
                      type="checkbox"
                      checked={alsUseOllama}
                      onChange={(e) => setAlsUseOllama(e.target.checked)}
                    />
                    Use Ollama for Realistic Terms
                  </label>
                  <p style={{ fontSize: '0.85rem', color: '#6b7280', marginTop: '0.25rem' }}>
                    When enabled, uses AI to generate realistic medical terms (adverse events, medications, etc.)
                  </p>
                </div>

                <div style={{ marginTop: '2rem', display: 'flex', gap: '1rem', justifyContent: 'space-between' }}>
                  <button 
                    onClick={() => {
                      setCurrentStep(1);
                      setAlsStructure(null);
                      setAlsJobId(null);
                      setAlsDictionary(null);
                      setSelectedDataset(null);
                      setFieldSearchTerm('');
                      setShowAllFields(false);
                    }}
                    style={{ 
                      background: '#f0f0f0', 
                      color: '#6b7280',
                      padding: '0.75rem 1.5rem',
                      border: '1px solid #ddd',
                      borderRadius: '6px',
                      cursor: 'pointer'
                    }}
                  >
                    ↶ Upload Different Template
                  </button>
                  <button 
                    onClick={() => setCurrentStep(2)}
                    className="primary"
                    style={{ flex: 1 }}
                  >
                    Continue to Dataset Selection & Configure →
                  </button>
                </div>
              </div>
            )}

            {/* Step 2: Volume Configuration */}
            {currentStep === 2 && (
              <div className="step-content">
            <h2>Step 2: Configure Data Generation</h2>
            
            {selectedMode === 'als' && alsStructure ? (
              <>
                <p key="als-intro">Select which datasets from your ALS template to generate, and optionally add non-EDC datasets.</p>
                {/* ALS datasets from template */}
                {alsDictionary?.datasets?.length > 0 && (
                  <div key="als-datasets" style={{ marginTop: '1.5rem' }}>
                    <h3 style={{ color: '#3C2DDA', marginBottom: '1rem', paddingBottom: '0.5rem', borderBottom: '2px solid #3C2DDA' }}>
                      ALS Template Datasets ({alsDictionary.datasets.length})
                    </h3>
                    <div style={{ display: 'flex', gap: '0.5rem', marginBottom: '1rem', flexWrap: 'wrap' }}>
                      <button
                        type="button"
                        onClick={() => setSelectedALSDatasets(alsDictionary.datasets.map(d => d.id))}
                        style={{ padding: '0.4rem 0.75rem', fontSize: '0.9rem', border: '1px solid #3C2DDA', borderRadius: '6px', background: '#f0f4ff', color: '#3C2DDA', cursor: 'pointer' }}
                      >
                        Select All
                      </button>
                      <button
                        type="button"
                        onClick={() => setSelectedALSDatasets([])}
                        style={{ padding: '0.4rem 0.75rem', fontSize: '0.9rem', border: '1px solid #6b7280', borderRadius: '6px', background: '#f9fafb', color: '#6b7280', cursor: 'pointer' }}
                      >
                        Deselect All
                      </button>
                    </div>
                    <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(220px, 1fr))', gap: '0.75rem' }}>
                      {alsDictionary.datasets.map(ds => (
                        <div
                          key={ds.id}
                          onClick={() => {
                            if (selectedALSDatasets.includes(ds.id)) {
                              setSelectedALSDatasets(selectedALSDatasets.filter(id => id !== ds.id));
                            } else {
                              setSelectedALSDatasets([...selectedALSDatasets, ds.id]);
                            }
                          }}
                          style={{
                            border: `2px solid ${selectedALSDatasets.includes(ds.id) ? '#3C2DDA' : '#e0e0e0'}`,
                            borderRadius: '8px',
                            padding: '1rem',
                            cursor: 'pointer',
                            background: selectedALSDatasets.includes(ds.id) ? '#f0f4ff' : 'white',
                          }}
                        >
                          <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                            <input type="checkbox" checked={selectedALSDatasets.includes(ds.id)} readOnly style={{ width: '18px', height: '18px' }} />
                            <strong>{ds.id}</strong>
                          </div>
                          {ds.name && ds.name !== ds.id && <p style={{ margin: '0.35rem 0 0 1.5rem', fontSize: '0.85rem', color: '#6b7280' }}>{ds.name}</p>}
                        </div>
                      ))}
                    </div>
                  </div>
                )}
                {/* Non-EDC datasets */}
                {availableDatasets?.non_edc_catalog && Object.keys(availableDatasets.non_edc_catalog).length > 0 && (
                  <div key="non-edc-datasets" style={{ marginTop: '2rem' }}>
                    <h3 className="section-title" style={{ marginBottom: '1rem', paddingBottom: '0.5rem' }}>
                      Non-EDC Datasets (optional)
                    </h3>
                    <p style={{ fontSize: '0.9rem', color: '#6b7280', marginBottom: '0.5rem' }}>Add supporting non-EDC data sources.</p>
                    <div style={{ display: 'flex', gap: '0.5rem', marginBottom: '1rem', flexWrap: 'wrap' }}>
                      <button
                        type="button"
                        onClick={() => {
                          const allSources = Object.keys(availableDatasets.non_edc_catalog || {});
                          const allCodes = (allSources || []).reduce((acc, key) => {
                            const info = availableDatasets.non_edc_catalog[key];
                            return acc.concat((info && info.datasets) ? (info.datasets || []).map(d => d.code || d) : []);
                          }, []);
                          setSelectedNonEDCSources(allSources);
                          setSelectedNonEDCDatasets([...new Set([...(selectedNonEDCDatasets || []), ...allCodes])]);
                        }}
                        style={{ padding: '0.4rem 0.75rem', fontSize: '0.9rem', border: '1px solid #040D43', borderRadius: '6px', background: '#f5f0ff', color: '#040D43', cursor: 'pointer' }}
                      >
                        Select All Non-EDC
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setSelectedNonEDCSources([]);
                          setSelectedNonEDCDatasets([]);
                        }}
                        style={{ padding: '0.4rem 0.75rem', fontSize: '0.9rem', border: '1px solid #6b7280', borderRadius: '6px', background: '#f9fafb', color: '#6b7280', cursor: 'pointer' }}
                      >
                        Deselect All Non-EDC
                      </button>
                    </div>
                    <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(280px, 1fr))', gap: '1rem' }}>
                      {Object.entries(availableDatasets.non_edc_catalog).map(([sourceId, source]) => (
                        <div key={sourceId} style={{ border: '1px solid #ddd', borderRadius: '8px', padding: '1rem', background: '#fafafa' }}>
                          <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', marginBottom: '0.5rem' }}>
                            <input
                              type="checkbox"
                              checked={selectedNonEDCSources.includes(sourceId)}
                              onChange={() => {
                                if (selectedNonEDCSources.includes(sourceId)) {
                                  setSelectedNonEDCSources(selectedNonEDCSources.filter(s => s !== sourceId));
                                  setSelectedNonEDCDatasets(selectedNonEDCDatasets.filter(d => !(source.datasets || []).map(ds => ds.code).includes(d)));
                                } else {
                                  setSelectedNonEDCSources([...selectedNonEDCSources, sourceId]);
                                  setSelectedNonEDCDatasets([...selectedNonEDCDatasets, ...(source.datasets || []).map(ds => ds.code)]);
                                }
                              }}
                              style={{ width: '18px', height: '18px' }}
                            />
                            <strong>{source.name || sourceId}</strong>
                          </div>
                          {(source.datasets || []).map((ds, idx) => (
                            <div key={ds.code ? `${sourceId}-${ds.code}` : `${sourceId}-ds-${idx}`} style={{ marginLeft: '1.5rem', fontSize: '0.9rem', color: '#555' }}>
                              <input
                                type="checkbox"
                                checked={selectedNonEDCDatasets.includes(ds.code)}
                                onChange={() => {
                                  if (selectedNonEDCDatasets.includes(ds.code)) {
                                    setSelectedNonEDCDatasets(selectedNonEDCDatasets.filter(c => c !== ds.code));
                                  } else {
                                    setSelectedNonEDCDatasets([...selectedNonEDCDatasets, ds.code]);
                                    if (!selectedNonEDCSources.includes(sourceId)) setSelectedNonEDCSources([...selectedNonEDCSources, sourceId]);
                                  }
                                }}
                                style={{ marginRight: '0.5rem' }}
                              />
                              {ds.code} {ds.description && `— ${ds.description}`}
                            </div>
                          ))}
                        </div>
                      ))}
                    </div>
                  </div>
                )}
                {loadingDatasets && <p key="als-loading" style={{ marginTop: '1rem', color: '#6b7280' }}>Loading non-EDC options...</p>}
                <div key="als-config" className="config-section" style={{ marginTop: '2rem' }}>
                  <label>Number of Subjects</label>
                  <input
                    type="number"
                    value={alsNumSubjects === '' ? '' : alsNumSubjects}
                    onChange={(e) => setAlsNumSubjects(e.target.value === '' ? '' : parseInt(e.target.value) || 100)}
                    min="10"
                    max="10000"
                  />
                </div>
                <div key="als-output-format" className="config-section" style={{ marginTop: '1rem' }}>
                  <label>Output Format</label>
                  <select
                    value={outputFormat}
                    onChange={(e) => setOutputFormat(e.target.value)}
                    style={{ width: '100%', padding: '0.75rem', fontSize: '1rem', border: '1px solid #e5e7eb', borderRadius: '6px' }}
                  >
                    <option value="csv">CSV</option>
                    <option value="excel">Excel (.xlsx)</option>
                    <option value="parquet">Parquet</option>
                    <option value="json">JSON</option>
                  </select>
                </div>
                <div key="als-unplanned" className="config-section" style={{ marginTop: '1rem' }}>
                  <label>Unplanned visit %</label>
                  <input
                    type="number"
                    value={generationConfig.unplanned_visit_pct ?? 10}
                    onChange={(e) => setGenerationConfig(prev => ({ ...prev, unplanned_visit_pct: parseFloat(e.target.value) || 0 }))}
                    min="0"
                    max="50"
                    step="1"
                    style={{ width: '6rem', padding: '0.5rem', border: '1px solid #e5e7eb', borderRadius: '6px' }}
                  />
                  <p style={{ fontSize: '0.85rem', color: '#6b7280', marginTop: '0.25rem' }}>Percentage of unplanned/unscheduled visits (0–50%).</p>
                </div>
                {selectedALSDatasets && selectedALSDatasets.length > 0 && (() => {
                  const recordConfig = (availableDatasets?.sdtm_domain_record_config && availableDatasets.sdtm_domain_record_config.length > 0)
                    ? availableDatasets.sdtm_domain_record_config
                    : FALLBACK_SDTM_RECORD_CONFIG;
                  const selectedSet = new Set((selectedALSDatasets || []).map(d => String(d).toUpperCase()));
                  const rows = recordConfig.filter(r => selectedSet.has(String(r.domain || '').toUpperCase()));
                  const numVisits = alsStructure?.num_visits || 0;
                  const tblBorder = '#e5e7eb';
                  const headerBg = '#3C2DDA';
                  const headerColor = '#fff';
                  const parseEventRate = (knob) => {
                    if (!knob || !String(knob).includes('event_rate:')) return { pct: 0.3, max: 2 };
                    const rest = String(knob).split('event_rate:')[1] || '';
                    if (rest.includes('@')) { const [p, m] = rest.split('@'); return { pct: parseFloat(p) || 0.3, max: parseInt(m, 10) || 2 }; }
                    return { pct: parseFloat(rest) || 0.3, max: 2 };
                  };
                  const getPerVisitN = (domain) => {
                    const k = (generationConfig.domain_knobs || {})[domain];
                    if (k && String(k).includes('per_visit:')) return String(k).split('per_visit:')[1] || '1';
                    return numVisits ? String(numVisits) : '1';
                  };
                  const setEventRate = (domain, pct, max) => setGenerationConfig(prev => ({ ...prev, domain_knobs: { ...(prev.domain_knobs || {}), [domain]: `event_rate:${Number(pct) || 0.3}@${Math.max(1, parseInt(max, 10) || 2)}` } }));
                  const setPerVisit = (domain, n) => setGenerationConfig(prev => ({ ...prev, domain_knobs: { ...(prev.domain_knobs || {}), [domain]: `per_visit:${Math.max(1, parseInt(n, 10) || 1)}` } }));
                  const renderEventRateInput = (row, which) => {
                    const domain = row.domain;
                    const { pct, max } = parseEventRate((generationConfig.domain_knobs || {})[domain] || 'event_rate:0.3@2');
                    const key1 = `${domain}_er1`, key2 = `${domain}_er2`;
                    const displayVal = which === 1
                      ? (recordConfigOverrides[key1] !== undefined ? recordConfigOverrides[key1] : String(Math.round(pct * 100)))
                      : (recordConfigOverrides[key2] !== undefined ? recordConfigOverrides[key2] : String(max));
                    const key = which === 1 ? key1 : key2;
                    return (
                      <input
                        type="number"
                        min={which === 1 ? 0 : 1}
                        max={which === 1 ? 100 : 20}
                        step={1}
                        value={displayVal}
                        onChange={e => setRecordConfigOverride(key, e.target.value)}
                        onBlur={() => {
                          const v = recordConfigOverrides[key] !== undefined ? recordConfigOverrides[key] : (which === 1 ? String(Math.round(pct * 100)) : String(max));
                          if (which === 1) {
                            const p = Math.min(100, Math.max(0, Number(v) || 0)) / 100;
                            setEventRate(domain, p, max);
                          } else {
                            const m = Math.max(1, parseInt(v, 10) || 2);
                            setEventRate(domain, pct, m);
                          }
                          clearRecordConfigOverride(key);
                        }}
                        style={{ width: '4rem', padding: '0.35rem', border: `1px solid ${tblBorder}`, borderRadius: '4px' }}
                      />
                    );
                  };
                  return (
                    <div key="als-domain-tbl" style={{ marginTop: '2rem' }}>
                      <h3 style={{ marginBottom: '0.75rem', fontSize: '1.1rem', color: '#374151', fontWeight: '600' }}>SDTM Domain Record Configuration</h3>
                      <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: '0.9rem', background: '#f9fafb', border: `1px solid ${tblBorder}` }}>
                        <thead>
                          <tr>
                            <th style={{ padding: '0.5rem 0.75rem', textAlign: 'left', background: headerBg, color: headerColor, borderBottom: `1px solid ${tblBorder}` }}>Domain</th>
                            <th style={{ padding: '0.5rem 0.75rem', textAlign: 'left', background: headerBg, color: headerColor, borderBottom: `1px solid ${tblBorder}` }}>Input 1</th>
                            <th style={{ padding: '0.5rem 0.75rem', textAlign: 'left', background: headerBg, color: headerColor, borderBottom: `1px solid ${tblBorder}` }}>Input 2</th>
                            <th style={{ padding: '0.5rem 0.75rem', textAlign: 'left', background: headerBg, color: headerColor, borderBottom: `1px solid ${tblBorder}` }}>Input 3</th>
                          </tr>
                        </thead>
                        <tbody>
                          {rows.map(row => (
                            <tr key={row.domain} style={{ borderBottom: `1px solid ${tblBorder}` }}>
                              <td style={{ padding: '0.5rem 0.75rem', fontWeight: '500', color: '#374151', borderBottom: `1px solid ${tblBorder}` }}>{row.domain} — {row.domain_label}</td>
                              <td style={{ padding: '0.5rem 0.75rem', borderBottom: `1px solid ${tblBorder}` }}>
                                {row.input1_type === 'enter' ? (
                                  row.knob_map === 'event_rate' ? (
                                    <>
                                      {row.input1_label && <div style={{ fontSize: '0.8rem', color: '#6b7280' }}>{row.input1_label}</div>}
                                      {renderEventRateInput(row, 1)}
                                    </>
                                  ) : row.knob_map === 'sv' ? null : (row.input2_type === 'enter' && row.knob_map === 'per_visit' ? (
                                    <>
                                      {row.input1_label && <div style={{ fontSize: '0.8rem', color: '#6b7280' }}>{row.input1_label}</div>}
                                      <span style={{ color: '#6b7280' }}>{String(row.input1_default ?? '—')}</span>
                                    </>
                                  ) : (
                                    <>
                                      {row.input1_label && <div style={{ fontSize: '0.8rem', color: '#6b7280' }}>{row.input1_label}</div>}
                                      <span style={{ color: '#6b7280' }}>{String(row.input1_default ?? '—')}</span>
                                    </>
                                  ))
                                ) : (
                                  <>
                                    {row.input1_label && <div style={{ fontSize: '0.8rem', color: '#6b7280' }}>{row.input1_label}</div>}
                                    <span style={{ color: '#6b7280' }}>{String(row.input1_default ?? '—')}</span>
                                  </>
                                )}
                              </td>
                              <td style={{ padding: '0.5rem 0.75rem', borderBottom: `1px solid ${tblBorder}` }}>
                                {row.input2_type === 'enter' ? (
                                  row.knob_map === 'sv' ? (
                                    <>
                                      {row.input2_label && <div style={{ fontSize: '0.8rem', color: '#6b7280' }}>{row.input2_label}</div>}
                                      <input
                                        type="number"
                                        min="0"
                                        max="100"
                                        step="1"
                                        value={recordConfigOverrides['SV_pct'] !== undefined ? recordConfigOverrides['SV_pct'] : String(Math.round((generationConfig.sv_attendance_pct ?? 1) * 100))}
                                        onChange={e => setRecordConfigOverride('SV_pct', e.target.value)}
                                        onBlur={() => {
                                          const v = recordConfigOverrides['SV_pct'] !== undefined ? recordConfigOverrides['SV_pct'] : String(Math.round((generationConfig.sv_attendance_pct ?? 1) * 100));
                                          setGenerationConfig(prev => ({ ...prev, sv_attendance_pct: Math.min(1, Math.max(0, (Number(v) || 0) / 100)) }));
                                          clearRecordConfigOverride('SV_pct');
                                        }}
                                        style={{ width: '5rem', padding: '0.35rem', border: `1px solid ${tblBorder}`, borderRadius: '4px' }}
                                      />
                                    </>
                                  ) : row.knob_map === 'event_rate' ? (
                                    <>
                                      {row.input2_label && <div style={{ fontSize: '0.8rem', color: '#6b7280' }}>{row.input2_label}</div>}
                                      {renderEventRateInput(row, 2)}
                                    </>
                                  ) : row.knob_map === 'per_visit' ? (
                                    <>
                                      {row.input2_label && <div style={{ fontSize: '0.8rem', color: '#6b7280' }}>{row.input2_label}</div>}
                                      <input
                                        type="number"
                                        min="1"
                                        value={recordConfigOverrides[`${row.domain}_pv2`] !== undefined ? recordConfigOverrides[`${row.domain}_pv2`] : getPerVisitN(row.domain)}
                                        onChange={e => setRecordConfigOverride(`${row.domain}_pv2`, e.target.value)}
                                        onBlur={() => {
                                          const v = recordConfigOverrides[`${row.domain}_pv2`] !== undefined ? recordConfigOverrides[`${row.domain}_pv2`] : getPerVisitN(row.domain);
                                          setPerVisit(row.domain, v);
                                          clearRecordConfigOverride(`${row.domain}_pv2`);
                                        }}
                                        style={{ width: '4rem', padding: '0.35rem', border: `1px solid ${tblBorder}`, borderRadius: '4px' }}
                                      />
                                    </>
                                  ) : (
                                    <>
                                      {row.input2_label && <div style={{ fontSize: '0.8rem', color: '#6b7280' }}>{row.input2_label}</div>}
                                      <span style={{ color: '#6b7280' }}>{String(row.input2_default ?? '—')}</span>
                                    </>
                                  )
                                ) : (
                                  <>
                                    {row.input2_label && <div style={{ fontSize: '0.8rem', color: '#6b7280' }}>{row.input2_label}</div>}
                                    <span style={{ color: '#6b7280' }}>{row.input2_label && numVisits && row.domain === 'SV' ? `Visits: ${numVisits}` : String(row.input2_default ?? '—')}</span>
                                  </>
                                )}
                              </td>
                              <td style={{ padding: '0.5rem 0.75rem', borderBottom: `1px solid ${tblBorder}` }}>
                                {row.input3_label && <div style={{ fontSize: '0.8rem', color: '#6b7280' }}>{row.input3_label}</div>}
                                {row.input3_type === 'enter' ? (
                                  row.knob_map === 'per_visit' ? (
                                    <input
                                      type="number"
                                      min="1"
                                      value={recordConfigOverrides[`${row.domain}_pv3`] !== undefined ? recordConfigOverrides[`${row.domain}_pv3`] : getPerVisitN(row.domain)}
                                      onChange={e => setRecordConfigOverride(`${row.domain}_pv3`, e.target.value)}
                                      onBlur={() => {
                                        const v = recordConfigOverrides[`${row.domain}_pv3`] !== undefined ? recordConfigOverrides[`${row.domain}_pv3`] : getPerVisitN(row.domain);
                                        setPerVisit(row.domain, v);
                                        clearRecordConfigOverride(`${row.domain}_pv3`);
                                      }}
                                      style={{ width: '4rem', padding: '0.35rem', border: `1px solid ${tblBorder}`, borderRadius: '4px' }}
                                    />
                                  ) : (
                                    <span style={{ color: '#6b7280' }}>{row.input3_default != null && row.input3_default !== '' ? String(row.input3_default) : '—'}</span>
                                  )
                                ) : (
                                  <span style={{ color: '#6b7280' }}>{row.input3_default != null && row.input3_default !== '' ? String(row.input3_default) : '—'}</span>
                                )}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  );
                })()}
                {/* Custom dataset in ALS mode */}
                <div key="als-custom-dataset" className="config-section" style={{ marginTop: '2rem', padding: '1rem', background: '#f9fafb', borderRadius: '8px', border: '1px solid #e5e7eb' }}>
                  <h3 style={{ marginTop: 0, marginBottom: '0.5rem', fontSize: '1.1rem', color: '#374151' }}>Custom dataset</h3>
                  <p style={{ fontSize: '0.9rem', color: '#6b7280', marginBottom: '1rem' }}>
                    Full name, short code (e.g. XY), then add variables (name, type, length, format; date/time). Data will be generated for custom datasets.
                  </p>
                  <div style={{ display: 'flex', gap: '0.75rem', flexWrap: 'wrap', alignItems: 'flex-end', marginBottom: '1rem' }}>
                    <input placeholder="Full dataset name" value={customDatasetForm.name} onChange={(e) => setCustomDatasetForm(f => ({ ...f, name: (e.target.value || '').slice(0, 128) }))} style={{ padding: '0.5rem', minWidth: '160px', border: '1px solid #e5e7eb', borderRadius: '4px' }} />
                    <input placeholder="Short code (e.g. XY)" value={customDatasetForm.code} onChange={(e) => setCustomDatasetForm(f => ({ ...f, code: (e.target.value || '').toUpperCase().slice(0, 8) }))} style={{ padding: '0.5rem', width: '100px', border: '1px solid #e5e7eb', borderRadius: '4px' }} />
                    <button
                      type="button"
                      onClick={() => {
                        const code = (customDatasetForm.code || '').trim().toUpperCase();
                        const name = (customDatasetForm.name || code || 'Custom').trim();
                        if (!code || code.length < 2) { alert('Short code must be at least 2 characters'); return; }
                        if (customDatasets.some(c => c.code === code)) { alert('Custom dataset code already added'); return; }
                        setCustomDatasets(prev => [...prev, { code, name, variables: [] }]);
                        setCustomDatasetForm(prev => ({ ...prev, code: '', name: '', variables: [] }));
                      }}
                      style={{ padding: '0.5rem 1rem', background: '#3C2DDA', color: '#fff', border: 'none', borderRadius: '6px', cursor: 'pointer', fontSize: '0.9rem' }}
                    >
                      Add custom dataset
                    </button>
                  </div>
                  {customDatasets.length > 0 && (
                    <>
                      <div style={{ marginBottom: '0.75rem', fontWeight: '600', color: '#374151' }}>Custom datasets</div>
                      {customDatasets.map((cd, cdIdx) => (
                        <div key={cd.code} style={{ marginBottom: '1rem', padding: '0.75rem', background: '#fff', borderRadius: '6px', border: '1px solid #e5e7eb' }}>
                          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.5rem', flexWrap: 'wrap', gap: '0.5rem' }}>
                            <span style={{ color: '#374151' }}><strong>{cd.code}</strong> — {cd.name}</span>
                            <div style={{ display: 'flex', gap: '0.5rem' }}>
                              <button type="button" disabled={suggestingVariablesFor === cd.code} onClick={async () => { setSuggestingVariablesFor(cd.code); try { const res = await api.suggestCustomDatasetVariables(cd.name, cd.code, null); const vars = (res.variables || []).map(v => ({ ...v, is_date: (v.datatype === 'date' || v.datatype === 'datetime'), is_time: (v.datatype === 'time' || v.datatype === 'datetime') })); const existingNames = (customDatasets[cdIdx]?.variables || []).map(x => (x.name || '').toUpperCase()); const toAdd = vars.filter(v => !existingNames.includes((v.name || '').toUpperCase())); if (toAdd.length > 0) setCustomDatasets(prev => prev.map((d, i) => i === cdIdx ? { ...d, variables: [...d.variables, ...toAdd] } : d)); else alert('No new variables to add. Essential identifiers may already be present.'); } catch (e) { alert('Could not suggest variables: ' + (e.message || 'Check backend.')); } finally { setSuggestingVariablesFor(null); } }} style={{ padding: '0.35rem 0.6rem', background: '#6b7280', color: '#fff', border: 'none', borderRadius: '4px', cursor: suggestingVariablesFor === cd.code ? 'not-allowed' : 'pointer', fontSize: '0.85rem' }}>{suggestingVariablesFor === cd.code ? 'Loading...' : 'Suggest variables'}</button>
                              <button type="button" onClick={() => setCustomDatasets(prev => prev.filter((_, i) => i !== cdIdx))} style={{ background: '#f3f4f6', color: '#6b7280', border: '1px solid #e5e7eb', padding: '0.25rem 0.5rem', borderRadius: '4px', cursor: 'pointer', fontSize: '0.85rem' }}>Remove</button>
                            </div>
                          </div>
                          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(100px, 1fr))', gap: '0.5rem', marginBottom: '0.5rem' }}>
                            <input placeholder="Variable name (letters, numbers, _)" id={`als-var-name-${cd.code}`} style={{ padding: '0.4rem', border: '1px solid #e5e7eb', borderRadius: '4px' }} />
                            <input placeholder="Label" id={`als-var-label-${cd.code}`} style={{ padding: '0.4rem', border: '1px solid #e5e7eb', borderRadius: '4px' }} />
                            <select id={`als-var-datatype-${cd.code}`} style={{ padding: '0.4rem', border: '1px solid #e5e7eb', borderRadius: '4px' }}>
                              <option value="text">text</option>
                              <option value="integer">integer</option>
                              <option value="float">float</option>
                              <option value="date">date</option>
                              <option value="datetime">datetime</option>
                              <option value="time">time</option>
                              <option value="boolean">boolean</option>
                            </select>
                            <input type="number" placeholder="Length" id={`als-var-length-${cd.code}`} style={{ padding: '0.4rem', border: '1px solid #e5e7eb', borderRadius: '4px' }} min="1" />
                            <input placeholder="Format" id={`als-var-format-${cd.code}`} style={{ padding: '0.4rem', border: '1px solid #e5e7eb', borderRadius: '4px' }} />
                            <label style={{ display: 'flex', alignItems: 'center', gap: '0.25rem', fontSize: '0.85rem', color: '#6b7280' }}><input type="checkbox" id={`als-var-isdate-${cd.code}`} /> Date</label>
                            <label style={{ display: 'flex', alignItems: 'center', gap: '0.25rem', fontSize: '0.85rem', color: '#6b7280' }}><input type="checkbox" id={`als-var-istime-${cd.code}`} /> Time</label>
                            <button
                              type="button"
                              onClick={() => {
                                let name = (document.getElementById(`als-var-name-${cd.code}`)?.value || '').trim().replace(/[^\w]/g, '_').slice(0, 64);
                                if (!name) { alert('Variable name is required (letters, numbers, underscore).'); return; }
                                const label = (document.getElementById(`als-var-label-${cd.code}`)?.value || '').trim() || name;
                                const datatype = document.getElementById(`als-var-datatype-${cd.code}`)?.value || 'text';
                                const lengthVal = document.getElementById(`als-var-length-${cd.code}`)?.value;
                                const format = (document.getElementById(`als-var-format-${cd.code}`)?.value || '').trim() || undefined;
                                const is_date = document.getElementById(`als-var-isdate-${cd.code}`)?.checked ?? false;
                                const is_time = document.getElementById(`als-var-istime-${cd.code}`)?.checked ?? false;
                                setCustomDatasets(prev => prev.map((d, i) => i === cdIdx ? { ...d, variables: [...d.variables, { name, label, datatype, length: lengthVal ? parseInt(lengthVal, 10) : undefined, format, is_date, is_time }] } : d));
                                ['als-var-name', 'als-var-label', 'als-var-length', 'als-var-format'].forEach(prefix => { const el = document.getElementById(`${prefix}-${cd.code}`); if (el) el.value = ''; });
                              }}
                              style={{ padding: '0.4rem 0.75rem', background: '#3C2DDA', color: '#fff', border: 'none', borderRadius: '6px', cursor: 'pointer', fontSize: '0.9rem' }}
                            >
                              Add variable
                            </button>
                          </div>
                          {cd.variables.length > 0 && (
                            <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: '0.85rem', border: '1px solid #e5e7eb' }}>
                              <thead>
                                <tr style={{ background: '#f3f4f6', borderBottom: '1px solid #e5e7eb' }}>
                                  <th style={{ padding: '0.35rem', textAlign: 'left', color: '#374151' }}>Name</th>
                                  <th style={{ padding: '0.35rem', textAlign: 'left', color: '#374151' }}>Label</th>
                                  <th style={{ padding: '0.35rem', textAlign: 'left', color: '#374151' }}>Type</th>
                                  <th style={{ padding: '0.35rem', textAlign: 'left', color: '#374151' }}>Length</th>
                                  <th style={{ padding: '0.35rem', textAlign: 'left', color: '#374151' }}>Format</th>
                                  <th style={{ padding: '0.35rem', textAlign: 'left', color: '#374151' }}>Date/Time</th>
                                  <th style={{ padding: '0.35rem' }}></th>
                                </tr>
                              </thead>
                              <tbody>
                                {cd.variables.map((v, vi) => (
                                  <tr key={vi} style={{ borderBottom: '1px solid #e5e7eb' }}>
                                    <td style={{ padding: '0.35rem', color: '#374151' }}>{v.name}</td>
                                    <td style={{ padding: '0.35rem', color: '#6b7280' }}>{(v.label || v.name || '').slice(0, 25)}</td>
                                    <td style={{ padding: '0.35rem', color: '#6b7280' }}>{v.datatype || 'text'}</td>
                                    <td style={{ padding: '0.35rem', color: '#6b7280' }}>{v.length ?? '—'}</td>
                                    <td style={{ padding: '0.35rem', color: '#6b7280' }}>{v.format || '—'}</td>
                                    <td style={{ padding: '0.35rem', color: '#6b7280' }}>{(v.is_date ? 'Date ' : '') + (v.is_time ? 'Time' : '') || '—'}</td>
                                    <td style={{ padding: '0.35rem' }}>
                                      <button type="button" onClick={() => setCustomDatasets(prev => prev.map((d, i) => i === cdIdx ? { ...d, variables: d.variables.filter((_, j) => j !== vi) } : d))} style={{ background: 'none', border: 'none', color: '#6b7280', cursor: 'pointer', fontSize: '0.85rem' }}>Remove</button>
                                    </td>
                                  </tr>
                                ))}
                              </tbody>
                            </table>
                          )}
                        </div>
                      ))}
                    </>
                  )}
                </div>
                <div key="als-buttons" className="button-group" style={{ marginTop: '2rem', display: 'flex', gap: '1rem', justifyContent: 'space-between' }}>
                  <button onClick={() => setCurrentStep(1.5)} style={{ background: '#f3f4f6', color: '#6b7280', border: '1px solid #e5e7eb' }}>← Previous Step</button>
                  <button onClick={() => setCurrentStep(3)} className="primary">Next: Configure Discrepancies →</button>
                </div>
              </>
            ) : (selectedMode === 'protocol' && protocolData) || (selectedMode === 'therapeutic_area' && selectedTherapeuticArea) ? (
              <>
                <div className="config-section">
                  <label>Number of Subjects</label>
                  <input
                    type="number"
                    value={generationConfig.num_subjects}
                    onChange={(e) => setGenerationConfig(prev => ({
                      ...prev,
                      num_subjects: parseInt(e.target.value) || 100
                    }))}
                    min="10"
                    max="10000"
                  />
                  {((selectedMode === 'protocol' && protocolData?.sample_size_from_protocol) || (selectedMode === 'therapeutic_area')) && (
                    <p style={{ fontSize: '0.85rem', color: '#6b7280', marginTop: '0.25rem' }}>
                      {selectedMode === 'protocol' ? `Protocol specifies: ${protocolData.sample_size_from_protocol} subjects` : `Therapeutic Area: ${selectedTherapeuticArea}`}
                    </p>
                  )}
                </div>

                {selectedMode === 'protocol' && protocolData?.visit_schedule && (
                  <div className="config-section" style={{ marginTop: '1.5rem' }}>
                    <label>
                      Visit Schedule (from protocol)
                      {protocolData.num_scheduled_visits && (
                        <span style={{ fontSize: '0.9rem', color: '#3C2DDA', marginLeft: '0.5rem', fontWeight: 'normal' }}>
                          ({protocolData.num_scheduled_visits} scheduled visits)
                        </span>
                      )}
                    </label>
                    <div style={{ 
                      background: '#f9f9f9', 
                      padding: '1rem', 
                      borderRadius: '6px',
                      border: '1px solid #ddd',
                      marginTop: '0.5rem',
                      maxHeight: '300px',
                      overflowY: 'auto'
                    }}>
                      {protocolData.visit_schedule.map((visit, idx) => (
                        <div key={idx} style={{ 
                          padding: '0.5rem', 
                          borderBottom: idx < protocolData.visit_schedule.length - 1 ? '1px solid #eee' : 'none',
                          display: 'flex',
                          justifyContent: 'space-between',
                          alignItems: 'center'
                        }}>
                          <div>
                            <strong>{visit.name}</strong>
                            <span style={{ marginLeft: '0.5rem', color: '#6b7280' }}>
                              - Day {visit.day}
                            </span>
                            {visit.window && (
                              <span style={{ marginLeft: '0.5rem', color: '#999', fontSize: '0.9rem' }}>
                                ({visit.window})
                              </span>
                            )}
                          </div>
                          <span style={{ color: '#999', fontSize: '0.85rem' }}>
                            Visit {idx + 1}
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                <div className="config-section" style={{ marginTop: '1.5rem' }}>
                  <label>Unplanned Visit Percentage</label>
                  <input
                    type="number"
                    value={generationConfig.unplanned_visit_pct}
                    onChange={(e) => setGenerationConfig(prev => ({
                      ...prev,
                      unplanned_visit_pct: parseFloat(e.target.value) || 0
                    }))}
                    min="0"
                    max="50"
                    step="1"
                  />
                  <p style={{ fontSize: '0.85rem', color: '#6b7280', marginTop: '0.25rem' }}>
                    Percentage of unplanned/unscheduled visits to add (0-50%)
                  </p>
                </div>

                <div className="config-section" style={{ marginTop: '1.5rem' }}>
                  <label>Output Format</label>
                  <select
                    value={outputFormat}
                    onChange={(e) => setOutputFormat(e.target.value)}
                    className="format-select"
                    style={{ width: '100%', padding: '0.75rem', fontSize: '1rem', border: '1px solid #ddd', borderRadius: '6px' }}
                  >
                    <option value="csv">CSV</option>
                    <option value="excel">Excel (.xlsx)</option>
                    <option value="parquet">Parquet</option>
                    <option value="json">JSON</option>
                  </select>
                </div>

                {/* Custom dataset: full name, short code, variables — grey + Hexaware blue; shown for protocol, TA, and ALS */}
                {(selectedMode === 'protocol' || selectedMode === 'therapeutic_area' || selectedMode === 'als') && (
                  <div className="config-section" style={{ marginTop: '2rem', padding: '1rem', background: '#f9fafb', borderRadius: '8px', border: '1px solid #e5e7eb' }}>
                    <h3 className="section-title" style={{ marginTop: 0, marginBottom: '0.5rem', fontSize: '1.1rem', color: '#374151' }}>Custom dataset</h3>
                    <p style={{ fontSize: '0.9rem', color: '#6b7280', marginBottom: '1rem' }}>
                      Full name, short code (e.g. XY), then add variables (name, type, length, format; date/time). Data will be generated for custom datasets.
                    </p>
                    <div style={{ display: 'flex', gap: '0.75rem', flexWrap: 'wrap', alignItems: 'flex-end', marginBottom: '1rem' }}>
                      <input placeholder="Full dataset name" value={customDatasetForm.name} onChange={(e) => setCustomDatasetForm(f => ({ ...f, name: (e.target.value || '').slice(0, 128) }))} style={{ padding: '0.5rem', minWidth: '160px', border: '1px solid #e5e7eb', borderRadius: '4px' }} />
                      <input placeholder="Short code (e.g. XY)" value={customDatasetForm.code} onChange={(e) => setCustomDatasetForm(f => ({ ...f, code: (e.target.value || '').toUpperCase().slice(0, 8) }))} style={{ padding: '0.5rem', width: '100px', border: '1px solid #e5e7eb', borderRadius: '4px' }} />
                      <button
                        type="button"
                        onClick={() => {
                          const code = (customDatasetForm.code || '').trim().toUpperCase();
                          const name = (customDatasetForm.name || code || 'Custom').trim();
                          if (!code || code.length < 2) { alert('Short code must be at least 2 characters'); return; }
                          if (customDatasets.some(c => c.code === code)) { alert('Custom dataset code already added'); return; }
                          setCustomDatasets(prev => [...prev, { code, name, variables: [] }]);
                          setCustomDatasetForm(prev => ({ ...prev, code: '', name: '', variables: [] }));
                        }}
                        style={{ padding: '0.5rem 1rem', background: '#3C2DDA', color: '#fff', border: 'none', borderRadius: '6px', cursor: 'pointer', fontSize: '0.9rem' }}
                      >
                        Add custom dataset
                      </button>
                    </div>
                    {customDatasets.length > 0 && (
                      <>
                        <div style={{ marginBottom: '0.75rem', fontWeight: '600', color: '#374151' }}>Custom datasets</div>
                        {customDatasets.map((cd, cdIdx) => (
                          <div key={cd.code} style={{ marginBottom: '1rem', padding: '0.75rem', background: '#fff', borderRadius: '6px', border: '1px solid #e5e7eb' }}>
                            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.5rem', flexWrap: 'wrap', gap: '0.5rem' }}>
                              <span style={{ color: '#374151' }}><strong>{cd.code}</strong> — {cd.name}</span>
                              <div style={{ display: 'flex', gap: '0.5rem' }}>
                                <button type="button" disabled={suggestingVariablesFor === cd.code} onClick={async () => { setSuggestingVariablesFor(cd.code); try { const ta = selectedMode === 'protocol' ? (protocolData?.therapeutic_area || '') : (selectedTherapeuticArea || ''); const res = await api.suggestCustomDatasetVariables(cd.name, cd.code, ta); const vars = (res.variables || []).map(v => ({ ...v, is_date: (v.datatype === 'date' || v.datatype === 'datetime'), is_time: (v.datatype === 'time' || v.datatype === 'datetime') })); const existingNames = (customDatasets[cdIdx]?.variables || []).map(x => (x.name || '').toUpperCase()); const toAdd = vars.filter(v => !existingNames.includes((v.name || '').toUpperCase())); if (toAdd.length > 0) setCustomDatasets(prev => prev.map((d, i) => i === cdIdx ? { ...d, variables: [...d.variables, ...toAdd] } : d)); else alert('No new variables to add. Essential identifiers may already be present.'); } catch (e) { alert('Could not suggest variables: ' + (e.message || 'Check backend.')); } finally { setSuggestingVariablesFor(null); } }} style={{ padding: '0.35rem 0.6rem', background: '#6b7280', color: '#fff', border: 'none', borderRadius: '4px', cursor: suggestingVariablesFor === cd.code ? 'not-allowed' : 'pointer', fontSize: '0.85rem' }}>{suggestingVariablesFor === cd.code ? 'Loading...' : 'Suggest variables'}</button>
                                <button type="button" onClick={() => setCustomDatasets(prev => prev.filter((_, i) => i !== cdIdx))} style={{ background: '#f3f4f6', color: '#6b7280', border: '1px solid #e5e7eb', padding: '0.25rem 0.5rem', borderRadius: '4px', cursor: 'pointer', fontSize: '0.85rem' }}>Remove</button>
                              </div>
                            </div>
                            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(100px, 1fr))', gap: '0.5rem', marginBottom: '0.5rem' }}>
                              <input placeholder="Variable name (letters, numbers, _)" id={`var-name-${cd.code}`} style={{ padding: '0.4rem', border: '1px solid #e5e7eb', borderRadius: '4px' }} />
                              <input placeholder="Label" id={`var-label-${cd.code}`} style={{ padding: '0.4rem', border: '1px solid #e5e7eb', borderRadius: '4px' }} />
                              <select id={`var-datatype-${cd.code}`} style={{ padding: '0.4rem', border: '1px solid #e5e7eb', borderRadius: '4px' }}>
                                <option value="text">text</option>
                                <option value="integer">integer</option>
                                <option value="float">float</option>
                                <option value="date">date</option>
                                <option value="datetime">datetime</option>
                                <option value="time">time</option>
                                <option value="boolean">boolean</option>
                              </select>
                              <input type="number" placeholder="Length" id={`var-length-${cd.code}`} style={{ padding: '0.4rem', border: '1px solid #e5e7eb', borderRadius: '4px' }} min="1" />
                              <input placeholder="Format" id={`var-format-${cd.code}`} style={{ padding: '0.4rem', border: '1px solid #e5e7eb', borderRadius: '4px' }} />
                              <label style={{ display: 'flex', alignItems: 'center', gap: '0.25rem', fontSize: '0.85rem', color: '#6b7280' }}>
                                <input type="checkbox" id={`var-isdate-${cd.code}`} /> Date
                              </label>
                              <label style={{ display: 'flex', alignItems: 'center', gap: '0.25rem', fontSize: '0.85rem', color: '#6b7280' }}>
                                <input type="checkbox" id={`var-istime-${cd.code}`} /> Time
                              </label>
                              <button
                                type="button"
                                onClick={() => {
                                  let name = (document.getElementById(`var-name-${cd.code}`)?.value || '').trim().replace(/[^\w]/g, '_').slice(0, 64);
                                  if (!name) { alert('Variable name is required (letters, numbers, underscore).'); return; }
                                  const label = (document.getElementById(`var-label-${cd.code}`)?.value || '').trim() || name;
                                  const datatype = document.getElementById(`var-datatype-${cd.code}`)?.value || 'text';
                                  const lengthVal = document.getElementById(`var-length-${cd.code}`)?.value;
                                  const format = (document.getElementById(`var-format-${cd.code}`)?.value || '').trim() || undefined;
                                  const is_date = document.getElementById(`var-isdate-${cd.code}`)?.checked ?? false;
                                  const is_time = document.getElementById(`var-istime-${cd.code}`)?.checked ?? false;
                                  setCustomDatasets(prev => prev.map((d, i) => i === cdIdx ? { ...d, variables: [...d.variables, { name, label, datatype, length: lengthVal ? parseInt(lengthVal, 10) : undefined, format, is_date, is_time }] } : d));
                                  ['var-name', 'var-label', 'var-length', 'var-format'].forEach(prefix => { const el = document.getElementById(`${prefix}-${cd.code}`); if (el) el.value = ''; });
                                }}
                                style={{ padding: '0.4rem 0.75rem', background: '#3C2DDA', color: '#fff', border: 'none', borderRadius: '6px', cursor: 'pointer', fontSize: '0.9rem' }}
                              >
                                Add variable
                              </button>
                            </div>
                            {cd.variables.length > 0 && (
                              <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: '0.85rem', border: '1px solid #e5e7eb' }}>
                                <thead>
                                  <tr style={{ background: '#f3f4f6', borderBottom: '1px solid #e5e7eb' }}>
                                    <th style={{ padding: '0.35rem', textAlign: 'left', color: '#374151' }}>Name</th>
                                    <th style={{ padding: '0.35rem', textAlign: 'left', color: '#374151' }}>Label</th>
                                    <th style={{ padding: '0.35rem', textAlign: 'left', color: '#374151' }}>Type</th>
                                    <th style={{ padding: '0.35rem', textAlign: 'left', color: '#374151' }}>Length</th>
                                    <th style={{ padding: '0.35rem', textAlign: 'left', color: '#374151' }}>Format</th>
                                    <th style={{ padding: '0.35rem', textAlign: 'left', color: '#374151' }}>Date/Time</th>
                                    <th style={{ padding: '0.35rem' }}></th>
                                  </tr>
                                </thead>
                                <tbody>
                                  {cd.variables.map((v, vi) => (
                                    <tr key={vi} style={{ borderBottom: '1px solid #e5e7eb' }}>
                                      <td style={{ padding: '0.35rem', color: '#374151' }}>{v.name}</td>
                                      <td style={{ padding: '0.35rem', color: '#6b7280' }}>{(v.label || v.name || '').slice(0, 25)}</td>
                                      <td style={{ padding: '0.35rem', color: '#6b7280' }}>{v.datatype || 'text'}</td>
                                      <td style={{ padding: '0.35rem', color: '#6b7280' }}>{v.length ?? '—'}</td>
                                      <td style={{ padding: '0.35rem', color: '#6b7280' }}>{v.format || '—'}</td>
                                      <td style={{ padding: '0.35rem', color: '#6b7280' }}>{(v.is_date ? 'Date ' : '') + (v.is_time ? 'Time' : '') || '—'}</td>
                                      <td style={{ padding: '0.35rem' }}>
                                        <button type="button" onClick={() => setCustomDatasets(prev => prev.map((d, i) => i === cdIdx ? { ...d, variables: d.variables.filter((_, j) => j !== vi) } : d))} style={{ background: 'none', border: 'none', color: '#6b7280', cursor: 'pointer', fontSize: '0.85rem' }}>Remove</button>
                                      </td>
                                    </tr>
                                  ))}
                                </tbody>
                              </table>
                            )}
                          </div>
                        ))}
                      </>
                    )}
                  </div>
                )}

                {/* SDTM Domain Record Configuration (protocol, TA only; ALS has its own table above) */}
                {(() => {
                  const hasProtocolOrTADatasets = (selectedEDCDatasets && selectedEDCDatasets.length > 0) || (selectedNonEDCDatasets && selectedNonEDCDatasets.length > 0) || (customDatasets && customDatasets.length > 0);
                  const showConfig = hasProtocolOrTADatasets && selectedMode !== 'als';
                  if (!showConfig) return (
                    <div style={{ marginTop: '2rem', padding: '1rem', background: '#f3f4f6', borderRadius: '6px', border: '1px solid #e5e7eb' }}>
                      <p style={{ margin: 0, color: '#6b7280', fontSize: '0.9rem' }}>Select datasets in Step 1.5 (or ALS template datasets above) to configure domain generation.</p>
                    </div>
                  );
                  const recordConfig = (availableDatasets?.sdtm_domain_record_config && availableDatasets.sdtm_domain_record_config.length > 0)
                    ? availableDatasets.sdtm_domain_record_config
                    : FALLBACK_SDTM_RECORD_CONFIG;
                  const selectedSet = new Set([...new Set([...(selectedEDCDatasets || []), ...(selectedNonEDCDatasets || []), ...(customDatasets || []).map(c => c.code)])].map(d => String(d).toUpperCase()));
                  const rows = recordConfig.filter(r => selectedSet.has(String(r.domain || '').toUpperCase()));
                  const numVisits = (selectedMode === 'protocol' && (protocolData?.num_scheduled_visits ?? protocolData?.visit_schedule?.length)) ||
                    (selectedMode === 'als' && (alsStructure?.num_visits || 0)) ||
                    (selectedMode === 'therapeutic_area' && (Number(taConfig.num_visits) || 0)) || 0;
                  const tblBorder = '#e5e7eb';
                  const headerBg = '#3C2DDA';
                  const headerColor = '#fff';
                  const parseEventRate = (knob) => {
                    if (!knob || !String(knob).includes('event_rate:')) return { pct: 0.3, max: 2 };
                    const rest = String(knob).split('event_rate:')[1] || '';
                    if (rest.includes('@')) { const [p, m] = rest.split('@'); return { pct: parseFloat(p) || 0.3, max: parseInt(m, 10) || 2 }; }
                    return { pct: parseFloat(rest) || 0.3, max: 2 };
                  };
                  const getPerVisitN = (domain) => {
                    const k = (generationConfig.domain_knobs || {})[domain];
                    if (k && String(k).includes('per_visit:')) return String(k).split('per_visit:')[1] || '1';
                    return numVisits ? String(numVisits) : '1';
                  };
                  const setEventRate = (domain, pct, max) => setGenerationConfig(prev => ({ ...prev, domain_knobs: { ...(prev.domain_knobs || {}), [domain]: `event_rate:${Number(pct) || 0.3}@${Math.max(1, parseInt(max, 10) || 2)}` } }));
                  const setPerVisit = (domain, n) => setGenerationConfig(prev => ({ ...prev, domain_knobs: { ...(prev.domain_knobs || {}), [domain]: `per_visit:${Math.max(1, parseInt(n, 10) || 1)}` } }));
                  const renderEventRateInput = (row, which) => {
                    const domain = row.domain;
                    const { pct, max } = parseEventRate((generationConfig.domain_knobs || {})[domain] || 'event_rate:0.3@2');
                    const key1 = `${domain}_er1`, key2 = `${domain}_er2`;
                    const displayVal = which === 1
                      ? (recordConfigOverrides[key1] !== undefined ? recordConfigOverrides[key1] : String(Math.round(pct * 100)))
                      : (recordConfigOverrides[key2] !== undefined ? recordConfigOverrides[key2] : String(max));
                    const key = which === 1 ? key1 : key2;
                    return (
                      <input
                        type="number"
                        min={which === 1 ? 0 : 1}
                        max={which === 1 ? 100 : 20}
                        step={1}
                        value={displayVal}
                        onChange={e => setRecordConfigOverride(key, e.target.value)}
                        onBlur={() => {
                          const v = recordConfigOverrides[key] !== undefined ? recordConfigOverrides[key] : (which === 1 ? String(Math.round(pct * 100)) : String(max));
                          if (which === 1) {
                            const p = Math.min(100, Math.max(0, Number(v) || 0)) / 100;
                            setEventRate(domain, p, max);
                          } else {
                            const m = Math.max(1, parseInt(v, 10) || 2);
                            setEventRate(domain, pct, m);
                          }
                          clearRecordConfigOverride(key);
                        }}
                        style={{ width: '4rem', padding: '0.35rem', border: `1px solid ${tblBorder}`, borderRadius: '4px' }}
                      />
                    );
                  };
                  return (
                    <div style={{ marginTop: '2rem' }}>
                      <h3 className="section-title" style={{ marginBottom: '0.75rem', fontSize: '1.1rem', color: '#374151', fontWeight: '600' }}>SDTM Domain Record Configuration</h3>
                      <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: '0.9rem', background: '#f9fafb', border: `1px solid ${tblBorder}` }}>
                        <thead>
                          <tr>
                            <th style={{ padding: '0.5rem 0.75rem', textAlign: 'left', background: headerBg, color: headerColor, borderBottom: `1px solid ${tblBorder}` }}>Domain</th>
                            <th style={{ padding: '0.5rem 0.75rem', textAlign: 'left', background: headerBg, color: headerColor, borderBottom: `1px solid ${tblBorder}` }}>Input 1</th>
                            <th style={{ padding: '0.5rem 0.75rem', textAlign: 'left', background: headerBg, color: headerColor, borderBottom: `1px solid ${tblBorder}` }}>Input 2</th>
                            <th style={{ padding: '0.5rem 0.75rem', textAlign: 'left', background: headerBg, color: headerColor, borderBottom: `1px solid ${tblBorder}` }}>Input 3</th>
                          </tr>
                        </thead>
                        <tbody>
                          {rows.map(row => (
                            <tr key={row.domain} style={{ borderBottom: `1px solid ${tblBorder}` }}>
                              <td style={{ padding: '0.5rem 0.75rem', fontWeight: '500', color: '#374151', borderBottom: `1px solid ${tblBorder}` }}>{row.domain} — {row.domain_label}</td>
                              <td style={{ padding: '0.5rem 0.75rem', borderBottom: `1px solid ${tblBorder}` }}>
                                {row.input1_type === 'enter' && row.knob_map === 'event_rate' ? (
                                  <>
                                    {row.input1_label && <div style={{ fontSize: '0.8rem', color: '#6b7280' }}>{row.input1_label}</div>}
                                    {renderEventRateInput(row, 1)}
                                  </>
                                ) : (
                                  <>
                                    {row.input1_label && <div style={{ fontSize: '0.8rem', color: '#6b7280' }}>{row.input1_label}</div>}
                                    <span style={{ color: '#6b7280' }}>{String(row.input1_default ?? '—')}</span>
                                  </>
                                )}
                              </td>
                              <td style={{ padding: '0.5rem 0.75rem', borderBottom: `1px solid ${tblBorder}` }}>
                                {row.input2_type === 'enter' ? (
                                  row.knob_map === 'sv' ? (
                                    <>
                                      {row.input2_label && <div style={{ fontSize: '0.8rem', color: '#6b7280' }}>{row.input2_label}</div>}
                                      <input
                                        type="number"
                                        min="0"
                                        max="100"
                                        step="1"
                                        value={recordConfigOverrides['SV_pct'] !== undefined ? recordConfigOverrides['SV_pct'] : String(Math.round((generationConfig.sv_attendance_pct ?? 1) * 100))}
                                        onChange={e => setRecordConfigOverride('SV_pct', e.target.value)}
                                        onBlur={() => {
                                          const v = recordConfigOverrides['SV_pct'] !== undefined ? recordConfigOverrides['SV_pct'] : String(Math.round((generationConfig.sv_attendance_pct ?? 1) * 100));
                                          setGenerationConfig(prev => ({ ...prev, sv_attendance_pct: Math.min(1, Math.max(0, (Number(v) || 0) / 100)) }));
                                          clearRecordConfigOverride('SV_pct');
                                        }}
                                        style={{ width: '5rem', padding: '0.35rem', border: `1px solid ${tblBorder}`, borderRadius: '4px' }}
                                      />
                                    </>
                                  ) : row.knob_map === 'event_rate' ? (
                                    <>
                                      {row.input2_label && <div style={{ fontSize: '0.8rem', color: '#6b7280' }}>{row.input2_label}</div>}
                                      {renderEventRateInput(row, 2)}
                                    </>
                                  ) : row.knob_map === 'per_visit' ? (
                                    <>
                                      {row.input2_label && <div style={{ fontSize: '0.8rem', color: '#6b7280' }}>{row.input2_label}</div>}
                                      <input
                                        type="number"
                                        min="1"
                                        value={recordConfigOverrides[`${row.domain}_pv2`] !== undefined ? recordConfigOverrides[`${row.domain}_pv2`] : getPerVisitN(row.domain)}
                                        onChange={e => setRecordConfigOverride(`${row.domain}_pv2`, e.target.value)}
                                        onBlur={() => {
                                          const v = recordConfigOverrides[`${row.domain}_pv2`] !== undefined ? recordConfigOverrides[`${row.domain}_pv2`] : getPerVisitN(row.domain);
                                          setPerVisit(row.domain, v);
                                          clearRecordConfigOverride(`${row.domain}_pv2`);
                                        }}
                                        style={{ width: '4rem', padding: '0.35rem', border: `1px solid ${tblBorder}`, borderRadius: '4px' }}
                                      />
                                    </>
                                  ) : (
                                    <>
                                      {row.input2_label && <div style={{ fontSize: '0.8rem', color: '#6b7280' }}>{row.input2_label}</div>}
                                      <span style={{ color: '#6b7280' }}>{String(row.input2_default ?? '—')}</span>
                                    </>
                                  )
                                ) : (
                                  <>
                                    {row.input2_label && <div style={{ fontSize: '0.8rem', color: '#6b7280' }}>{row.input2_label}</div>}
                                    <span style={{ color: '#6b7280' }}>{row.input2_label && numVisits && row.domain === 'SV' ? `Visits: ${numVisits}` : String(row.input2_default ?? '—')}</span>
                                  </>
                                )}
                              </td>
                              <td style={{ padding: '0.5rem 0.75rem', borderBottom: `1px solid ${tblBorder}` }}>
                                {row.input3_label && <div style={{ fontSize: '0.8rem', color: '#6b7280' }}>{row.input3_label}</div>}
                                {row.input3_type === 'enter' && row.knob_map === 'per_visit' ? (
                                  <input
                                    type="number"
                                    min="1"
                                    value={recordConfigOverrides[`${row.domain}_pv3`] !== undefined ? recordConfigOverrides[`${row.domain}_pv3`] : getPerVisitN(row.domain)}
                                    onChange={e => setRecordConfigOverride(`${row.domain}_pv3`, e.target.value)}
                                    onBlur={() => {
                                      const v = recordConfigOverrides[`${row.domain}_pv3`] !== undefined ? recordConfigOverrides[`${row.domain}_pv3`] : getPerVisitN(row.domain);
                                      setPerVisit(row.domain, v);
                                      clearRecordConfigOverride(`${row.domain}_pv3`);
                                    }}
                                    style={{ width: '4rem', padding: '0.35rem', border: `1px solid ${tblBorder}`, borderRadius: '4px' }}
                                  />
                                ) : (
                                  <span style={{ color: '#6b7280' }}>{row.input3_default != null && row.input3_default !== '' ? String(row.input3_default) : '—'}</span>
                                )}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  );
                })()}

                <div className="button-group" style={{ marginTop: '2rem', display: 'flex', gap: '1rem', justifyContent: 'space-between' }}>
                  <div style={{ display: 'flex', gap: '0.5rem' }}>
                    <button onClick={() => setCurrentStep(1.5)}>← Previous Step</button>
                    <button onClick={handleBackToSelection} style={{ background: '#f0f0f0', color: '#6b7280' }}>
                      ↶ Back to Selection
                    </button>
                  </div>
                  <button onClick={() => setCurrentStep(3)} className="primary">
                    Next: Configure Discrepancies →
                  </button>
                </div>
              </>
            ) : (
              <>
                <div className="config-section">
                  <label>Number of Subjects</label>
                  <input
                    type="number"
                    value={volumeConfig.num_subjects}
                    onChange={(e) => setVolumeConfig(prev => ({
                      ...prev,
                      num_subjects: parseInt(e.target.value)
                    }))}
                    min="10"
                    max="10000"
                  />
                </div>

            <div className="config-section">
              <label>Output Format</label>
              <select
                value={outputFormat}
                onChange={(e) => setOutputFormat(e.target.value)}
                className="format-select"
                style={{ width: '100%', padding: '0.75rem', fontSize: '1rem', border: '1px solid #ddd', borderRadius: '6px' }}
              >
                <option value="csv">CSV</option>
                <option value="excel">Excel (.xlsx)</option>
                <option value="parquet">Parquet</option>
                <option value="json">JSON</option>
              </select>
            </div>

            <h3 className="section-title">File Selection & Generation Order</h3>
            <p className="config-hint" style={{ color: '#6b7280', marginBottom: '1rem', fontSize: '0.9rem' }}>
              Select files to generate and use ↑↓ buttons to reorder (top = generated first)
            </p>
            <div className="file-selection-list" style={{ marginBottom: '2rem' }}>
              {Object.keys(domains).map((domain, index) => {
                const domainInfo = domains[domain];
                const isSelected = selectedFiles.includes(domain);
                const selectedIndex = selectedFiles.indexOf(domain);
                return (
                  <div key={domain} className={`file-selection-item ${isSelected ? 'selected' : ''}`} 
                    style={{ 
                      display: 'flex', 
                      alignItems: 'center', 
                      padding: '1rem', 
                      marginBottom: '0.5rem',
                      border: `2px solid ${isSelected ? '#3C2DDA' : '#e0e0e0'}`,
                      borderRadius: '8px',
                      background: isSelected ? '#f0f4ff' : '#fafafa'
                    }}>
                    <input
                      type="checkbox"
                      checked={isSelected}
                      onChange={(e) => {
                        if (e.target.checked) {
                          setSelectedFiles([...selectedFiles, domain]);
                        } else {
                          setSelectedFiles(selectedFiles.filter(d => d !== domain));
                        }
                      }}
                      style={{ marginRight: '1rem', width: '20px', height: '20px' }}
                    />
                    <div className="file-info" style={{ flex: 1 }}>
                      <h4 style={{ margin: 0, color: '#333' }}>{domain}</h4>
                      <p style={{ margin: '0.25rem 0 0 0', color: '#6b7280', fontSize: '0.9rem' }}>
                        {domainInfo.columns} columns • {domainInfo.total_rows || domainInfo.sample_rows || 0} rows • {domainInfo.format || 'csv'}
                      </p>
                    </div>
                    {isSelected && (
                      <div className="file-order-controls" style={{ display: 'flex', gap: '0.5rem' }}>
                        <span style={{ color: '#3C2DDA', fontWeight: 'bold', marginRight: '0.5rem' }}>#{selectedIndex + 1}</span>
                        <button
                          type="button"
                          onClick={() => {
                            const newOrder = [...selectedFiles];
                            const currentIdx = newOrder.indexOf(domain);
                            if (currentIdx > 0) {
                              [newOrder[currentIdx - 1], newOrder[currentIdx]] = [newOrder[currentIdx], newOrder[currentIdx - 1]];
                              setSelectedFiles(newOrder);
                            }
                          }}
                          disabled={selectedIndex === 0}
                          className="order-btn"
                          style={{ 
                            padding: '0.25rem 0.5rem', 
                            border: '1px solid #ddd', 
                            background: selectedIndex === 0 ? '#f0f0f0' : 'white',
                            cursor: selectedIndex === 0 ? 'not-allowed' : 'pointer',
                            borderRadius: '4px'
                          }}
                        >↑</button>
                        <button
                          type="button"
                          onClick={() => {
                            const newOrder = [...selectedFiles];
                            const currentIdx = newOrder.indexOf(domain);
                            if (currentIdx < newOrder.length - 1) {
                              [newOrder[currentIdx], newOrder[currentIdx + 1]] = [newOrder[currentIdx + 1], newOrder[currentIdx]];
                              setSelectedFiles(newOrder);
                            }
                          }}
                          disabled={selectedIndex === selectedFiles.length - 1}
                          className="order-btn"
                          style={{ 
                            padding: '0.25rem 0.5rem', 
                            border: '1px solid #ddd', 
                            background: selectedIndex === selectedFiles.length - 1 ? '#f0f0f0' : 'white',
                            cursor: selectedIndex === selectedFiles.length - 1 ? 'not-allowed' : 'pointer',
                            borderRadius: '4px'
                          }}
                        >↓</button>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>

            <h3>Rows Per File</h3>
            <div className="domain-grid">
              {selectedFiles.length > 0 ? selectedFiles.map(domain => {
                const domainInfo = domains[domain];
                const defaultValue = domainInfo.total_rows || domainInfo.sample_rows || 100;
                const currentValue = volumeConfig.domain_rows[domain];
                return (
                  <div key={domain} className="domain-card">
                    <h4>{domain}</h4>
                    <p>{domainInfo.columns} columns</p>
                    <input
                      type="number"
                      value={currentValue !== undefined ? currentValue : defaultValue}
                      onChange={(e) => {
                        const value = e.target.value === '' ? '' : parseInt(e.target.value);
                        setVolumeConfig(prev => ({
                          ...prev,
                          domain_rows: {
                            ...prev.domain_rows,
                            [domain]: value
                          }
                        }));
                      }}
                      onBlur={(e) => {
                        if (e.target.value === '' || isNaN(parseInt(e.target.value)) || parseInt(e.target.value) < 1) {
                          setVolumeConfig(prev => ({
                            ...prev,
                            domain_rows: {
                              ...prev.domain_rows,
                              [domain]: defaultValue
                            }
                          }));
                        }
                      }}
                      min="1"
                    />
                    <p className="row-hint" style={{ fontSize: '0.8rem', color: '#999', marginTop: '0.25rem' }}>
                      Default: {defaultValue} rows
                    </p>
                  </div>
                );
              }) : (
                <p style={{ color: '#999', fontStyle: 'italic' }}>Select files above to configure row counts</p>
              )}
            </div>

            <div className="button-group" style={{ display: 'flex', gap: '1rem', justifyContent: 'space-between' }}>
              <div style={{ display: 'flex', gap: '0.5rem' }}>
                <button onClick={() => setCurrentStep(1)}>← Previous Step</button>
                <button onClick={handleBackToSelection} style={{ background: '#f0f0f0', color: '#6b7280' }}>
                  ↶ Back to Selection
                </button>
              </div>
              <button onClick={() => setCurrentStep(3)} className="primary">
                Next: Configure Discrepancies →
              </button>
            </div>
              </>
            )}
          </div>
        )}

            {/* Step 3: Discrepancy Configuration */}
            {currentStep === 3 && (
              <div className="step-content">
            <h2 className="step-title">Step 3: Configure Discrepancies</h2>
            {selectedMode === 'protocol' && (
              <p style={{ fontSize: '0.95rem', color: '#6b7280', marginBottom: '1rem' }}>
                Set discrepancy options. Data is not generated until you click <strong>Generate Data</strong> in step 4.
              </p>
            )}
            {!taxonomy ? (
              <div className="loading">Loading discrepancy options...</div>
            ) : (
              <>
                <div className="preset-buttons">
                  <h3 className="section-title">Quick Presets</h3>
                  <button onClick={() => applyPreset('none')}>None (0%)</button>
                  <button onClick={() => applyPreset('conservative')}>Conservative (50%)</button>
                  <button onClick={() => applyPreset('moderate')}>Moderate (100%)</button>
                  <button onClick={() => applyPreset('aggressive')}>Aggressive (150%)</button>
                  <button onClick={() => applyPreset('stress')}>Stress Test (200%)</button>
                </div>

                <div className="summary-panel">
                  <h3>Estimated Total Discrepancies: {calculateTotalDiscrepancies()}%</h3>
                </div>

                <div className="categories-list">
                  {taxonomy.categories && taxonomy.categories.map(category => {
                    const categoryConfig = discrepancyConfig[category.id] || { enabled: false, subcategories: {} };
                    return (
                      <div key={category.id} className="category-card">
                        <div className="category-header">
                          <input
                            type="checkbox"
                            checked={categoryConfig.enabled || false}
                            onChange={() => toggleCategory(category.id)}
                          />
                          <h3>{category.name}</h3>
                          <p>{category.description}</p>
                        </div>

                        {categoryConfig.enabled && (() => {
                          const subcats = category.subcategories && category.subcategories.length > 0
                            ? category.subcategories
                            : (category.checks && category.checks.length > 0
                              ? [{ id: 'checks', name: 'Checks', checks: category.checks }]
                              : []);
                          return subcats.length > 0 && (
                          <div className="subcategories">
                            {subcats.map(subcategory => {
                              const subcategoryConfig = categoryConfig.subcategories?.[subcategory.id] || { enabled: false, checks: {} };
                              return (
                                <div key={subcategory.id} className="subcategory">
                                  <h4>{subcategory.name}</h4>
                                  <div className="checks-list">
                                    {subcategory.checks && subcategory.checks.map(check => {
                                      const checkConfig = subcategoryConfig.checks?.[check.id] || { enabled: false, percentage: 0 };
                                      return (
                                        <div key={check.id} className="check-item">
                                          <label>{check.name}</label>
                                          <input
                                            type="range"
                                            min="0"
                                            max="50"
                                            step="1"
                                            value={checkConfig.percentage || 0}
                                            onChange={(e) => updateCheckPercentage(
                                              category.id,
                                              subcategory.id,
                                              check.id,
                                              e.target.value
                                            )}
                                          />
                                          <span>
                                            {checkConfig.percentage || 0}%
                                          </span>
                                        </div>
                                      );
                                    })}
                                  </div>
                                </div>
                              );
                            })}
                          </div>
                          );
                        })()}
                      </div>
                    );
                  })}
                </div>
            </>
            )}

            <div className="button-group" style={{ display: 'flex', gap: '1rem', justifyContent: 'space-between' }}>
              <div style={{ display: 'flex', gap: '0.5rem' }}>
                <button onClick={() => {
                  if (selectedMode === 'als') {
                    setCurrentStep(1.5);
                  } else {
                    setCurrentStep(2);
                  }
                }}>← Previous Step</button>
                <button onClick={handleBackToSelection} style={{ background: '#f0f0f0', color: '#6b7280' }}>
                  ↶ Back to Selection
                </button>
              </div>
              <button 
                onClick={() => {
                  if (selectedMode === 'als') {
                    handleALSGenerate();
                  } else {
                    handleGenerate();
                  }
                }}
                className="primary" 
                disabled={!taxonomy}
              >
                Generate Data →
              </button>
            </div>
          </div>
        )}

            {/* Step 4: Generate data (runs only when user clicks Generate) */}
            {currentStep === 4 && (
              <div className="step-content">
            <h2>Step 4: Generate Data</h2>
            {selectedMode === 'als' && (
              <p style={{ color: '#3C2DDA', marginBottom: '1rem' }}>
                Generating realistic data from ALS template...
              </p>
            )}
            
            <div className="progress-container">
              <div className="progress-bar-fill" style={{ width: `${jobStatus?.progress || 0}%` }} />
            </div>
            
            <p className="progress-message">
              {jobStatus?.message || 'Starting generation...'}
            </p>
            <p className="progress-percent">{Math.round(jobStatus?.progress || 0)}%</p>
            
            <div className="button-group" style={{ marginTop: '2rem', display: 'flex', gap: '1rem', justifyContent: 'center' }}>
              <button 
                onClick={() => {
                  if (window.confirm('Going back will cancel the current generation. Are you sure?')) {
                    handleBackToSelection();
                  }
                }}
                style={{ 
                  background: '#fff3cd', 
                  color: '#856404',
                  border: '1px solid #ffc107'
                }}
              >
                ↶ Cancel & Back to Selection
              </button>
            </div>
          </div>
        )}

            {/* Step 5: Results – Download current run only; datasets list/preview only on Datasets tab */}
            {currentStep === 5 && (
              <div className="step-content">
                <h2 className="step-title">Step 5: Results</h2>
                
                {jobStatus?.status === 'completed' ? (
                  <>
                    <p style={{ color: '#6b7280', marginBottom: '1rem', fontSize: '0.95rem' }}>
                      Download the current run below. To view all stored runs, preview datasets, or switch between runs, go to the <strong>Datasets</strong> tab.
                    </p>
                    <div style={{ display: 'flex', gap: '0.75rem', marginBottom: '1rem', flexWrap: 'wrap' }}>
                      <button
                        className="primary"
                        onClick={async () => {
                          try {
                            const id = jobId || alsJobId;
                            const isAls = selectedMode === 'als';
                            const url = isAls ? `${API_URL}/api/download-als-data/${id}?type=clean` : `${API_URL}/api/download/${id}/clean`;
                            const res = await fetch(url);
                            if (!res.ok) throw new Error(res.statusText);
                            const blob = await res.blob();
                            const a = document.createElement('a');
                            a.href = window.URL.createObjectURL(blob);
                            a.download = isAls ? `ALS_DATA_CLEAN_${id}.zip` : `Synthetic_clean_data.zip`;
                            a.click();
                            window.URL.revokeObjectURL(a.href);
                          } catch (err) {
                            alert('Download failed: ' + (err.message || err));
                          }
                        }}
                      >
                        Download Clean (ZIP)
                      </button>
                      <button
                        className="primary"
                        onClick={async () => {
                          try {
                            const id = jobId || alsJobId;
                            const isAls = selectedMode === 'als';
                            const url = isAls ? `${API_URL}/api/download-als-data/${id}?type=discrepant` : `${API_URL}/api/download/${id}/discrepant`;
                            const res = await fetch(url);
                            if (!res.ok) throw new Error(res.statusText);
                            const blob = await res.blob();
                            const a = document.createElement('a');
                            a.href = window.URL.createObjectURL(blob);
                            a.download = isAls ? `ALS_DATA_DISCREPANT_${id}.zip` : `Synthetic_discrepant_data.zip`;
                            a.click();
                            window.URL.revokeObjectURL(a.href);
                          } catch (err) {
                            alert('Download failed: ' + (err.message || err));
                          }
                        }}
                      >
                        Download Discrepant (ZIP)
                      </button>
                    </div>

                    <div className="button-group" style={{ display: 'flex', gap: '1rem', justifyContent: 'space-between', marginTop: '1.5rem' }}>
                      <button onClick={handleBackToSelection} style={{ background: '#f0f0f0', color: '#6b7280' }}>
                        ↶ Back to Selection
                      </button>
                      <button
                        onClick={() => {
                          setCurrentStep(0);
                          setSelectedMode(null);
                          setJobId(null);
                          setAlsJobId(null);
                          setSelectedResultsJobId(null);
                          setJobFilesForResults({ clean: [], discrepant: [] });
                        }}
                        className="primary"
                      >
                        Start New Generation →
                      </button>
                    </div>
                  </>
                ) : (
                  <div className="error-message">
                    <h3 className="section-title">Generation Failed</h3>
                    <p>{jobStatus?.error || 'An unknown error occurred'}</p>
                    <button onClick={() => setCurrentStep(3)}>Back to Configuration</button>
                  </div>
                )}
              </div>
            )}
          </div>
        </>
      )}

      {/* Preview modal – global so it works from first page and Step 5 */}
      {previewModal.open && (
        <div
          style={{
            position: 'fixed',
            inset: 0,
            background: 'rgba(0,0,0,0.5)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            zIndex: 9999,
            padding: '1rem',
          }}
          onClick={() => setPreviewModal(prev => ({ ...prev, open: false }))}
        >
          <div
            className="download-card"
            style={{ maxWidth: '95vw', maxHeight: '90vh', overflow: 'auto', minWidth: '400px' }}
            onClick={e => e.stopPropagation()}
          >
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.5rem' }}>
              <h3 style={{ margin: 0 }}>Preview: {previewModal.fileName}</h3>
              <button type="button" onClick={() => setPreviewModal(prev => ({ ...prev, open: false }))}>Close</button>
            </div>
            {previewModal.loading ? (
              <p>Loading…</p>
            ) : (
              <>
                {previewModal.rowCount != null && (
                  <p style={{ fontSize: '0.85rem', color: '#6b7280', marginBottom: '0.5rem' }}>
                    Showing first {previewModal.rows?.length || 0} rows
                  </p>
                )}
                <div style={{ overflow: 'auto', maxHeight: '70vh' }}>
                  <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: '0.85rem' }}>
                    <thead>
                      <tr>
                        {(previewModal.columns || []).map((col, i) => (
                          <th key={i} style={{ border: '1px solid #ddd', padding: '0.35rem', textAlign: 'left', background: '#f5f5f5' }}>{col}</th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {(previewModal.rows || []).map((row, ri) => (
                        <tr key={ri}>
                          {(previewModal.columns || []).map((col, ci) => (
                            <td key={ci} style={{ border: '1px solid #ddd', padding: '0.35rem' }}>{String(row[col] ?? '')}</td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

export default App;
