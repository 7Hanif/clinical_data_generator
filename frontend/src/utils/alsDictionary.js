/**
 * Build normalized dictionary model from ALS metadata.
 * Single responsibility: ALS structure → UI dictionary.
 */
export function buildDictionaryFromALS(alsMetadata) {
  if (!alsMetadata) return null;

  const forms = alsMetadata.forms || [];
  const formNames = alsMetadata.form_names || [];
  let fieldsByForm = alsMetadata.fields_by_form || {};
  const allFields = alsMetadata.fields || [];
  const visits = alsMetadata.visits || [];
  const dataDictionaries = alsMetadata.data_dictionaries || {};

  const shouldRebuildFieldsByForm = Object.keys(fieldsByForm).length === 0 && allFields.length > 0;
  const keysDontMatch = formNames.length > 0 && Object.keys(fieldsByForm).length > 0 &&
    !formNames.some(fn => Object.keys(fieldsByForm).includes(fn));

  if (shouldRebuildFieldsByForm || keysDontMatch) {
    fieldsByForm = {};
    allFields.forEach(field => {
      let formName = field.formname || field.form_name || null;
      if (!formName && field.formoid) {
        const formoid = String(field.formoid).trim();
        const match = formoid.match(/\.\d+([A-Z]+)$/i);
        formName = match ? match[1] : formoid;
      }
      if (formName) {
        const key = String(formName).trim();
        if (!fieldsByForm[key]) fieldsByForm[key] = [];
        fieldsByForm[key].push(field);
      }
    });
  }

  let formsToProcess = forms;
  if (forms.length === 0 && formNames.length > 0) {
    formsToProcess = formNames.map(name => ({ formname: name, form_name: name, name: name }));
  }
  if (formsToProcess.length === 0 && Object.keys(fieldsByForm).length > 0) {
    formsToProcess = Object.keys(fieldsByForm).map(formName => ({ formname: formName, form_name: formName, name: formName }));
  }

  const datasets = formsToProcess.map(form => {
    let formName = (typeof form === 'string') ? form : (form.formname || form.form_name || form.name || 'Unknown');
    formName = String(formName).trim();

    let formFields = fieldsByForm[formName] || [];
    if (formFields.length === 0) {
      const formNameLower = formName.toLowerCase().trim();
      for (const key in fieldsByForm) {
        if (String(key).toLowerCase().trim() === formNameLower) {
          formFields = fieldsByForm[key];
          break;
        }
      }
    }
    if (formFields.length === 0 && allFields.length > 0) {
      formFields = allFields.filter(field => {
        const fieldFormName = String(field.formname || field.form_name || field.formoid || '').trim();
        return fieldFormName && (fieldFormName === formName.trim() || fieldFormName.toLowerCase() === formName.toLowerCase());
      });
    }

    const normalizedFields = formFields.map(field => {
      const fieldName = field.variablename || field.variable_nam || field.fieldname || field.field_name ||
        field.name || field.variable_name || '';
      const fieldLabel = field.fieldlabel || field.field_label || field.label || field.description || field.prompt || '';
      const fieldType = field.type || field.data_type || field.field_type || field.datatype || 'text';
      const required = field.required === true || field.required === 'Y' || field.required === 'Yes' ||
        field.mandatory === true || field.mandatory === 'Y' || field.mandatory === 'Yes';
      const codelistName = field.codelist || field.code_list || field.dropdown || field.values || field.datadictionaryoid || null;
      const length = field.length || field.max_length || field.size || field.maxlength || null;
      const format = field.format || field.date_format || field.time_format || field.displayformat || null;
      const role = field.role || field.field_role || field.role_code || null;
      const origin = field.origin || field.source || null;

      let codelist = null;
      if (field.valid_values && Array.isArray(field.valid_values) && field.valid_values.length > 0) {
        codelist = field.valid_values;
      } else if (codelistName && dataDictionaries[codelistName]) {
        const ddEntry = dataDictionaries[codelistName];
        if (Array.isArray(ddEntry)) {
          codelist = ddEntry.map(entry => entry.codedvalue || entry.coded_value || entry.value || entry).filter(v => v != null);
        } else if (typeof ddEntry === 'object') {
          codelist = Object.values(ddEntry);
        }
      } else if (codelistName) {
        codelist = codelistName;
      }

      return {
        name: fieldName,
        label: fieldLabel,
        type: fieldType,
        required,
        codelist,
        length,
        format,
        role,
        origin,
      };
    });

    return {
      id: formName,
      name: formName,
      fieldCount: normalizedFields.length,
      visitCount: visits.length || null,
      fields: normalizedFields,
    };
  });

  return {
    datasets,
    totals: { datasetCount: datasets.length, fieldCount: allFields.length, visitCount: visits.length },
  };
}
