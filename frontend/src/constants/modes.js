/**
 * Generation mode definitions (single responsibility).
 */
export const generationModes = [
  {
    id: 'protocol',
    title: 'Protocol',
    description: 'Upload a clinical trial protocol document. The system will extract study design, endpoints, inclusion/exclusion criteria, and generate raw clinical trial data based on the protocol specifications.',
    icon: '📄',
  },
  {
    id: 'therapeutic_area',
    title: 'Therapeutic Area',
    description: 'Select a therapeutic area (e.g., Oncology, Cardiology, Neurology). The system will use predefined templates and domain structures specific to that therapeutic area to generate appropriate clinical trial data.',
    icon: '💊',
  },
  {
    id: 'als',
    title: 'ALS',
    description: 'Generate synthetic clinical trial data using an Architect loader spreadsheet (ALS) template. Upload an ALS template file that defines the study structure, forms, fields, and data collection requirements. The system will parse the template and generate realistic raw datasets based on the architect loader spreadsheet.',
    icon: '📐',
  },
  {
    id: 'sample_data',
    title: 'Sample Data',
    description: 'Upload sample SDTM datasets (CSV, Excel, Parquet, JSON, or ZIP). The system will learn patterns from your sample data and generate synthetic datasets that preserve relationships and statistical properties.',
    icon: '📊',
  },
];
